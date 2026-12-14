from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.llm.client import LLMClient, get_llm_client
from app.models.entities import VivaSession, VivaTurn
from app.schemas.viva import (
    VivaAnswerRequest,
    VivaAnswerResponse,
    VivaCreate,
    VivaFeedbackOut,
    VivaHintResponse,
    VivaListResponse,
    VivaQuestionOut,
    VivaReportResponse,
    VivaSessionDetail,
    VivaSessionOut,
    VivaSessionSummary,
    VivaSkipResponse,
    VivaTurnOut,
)
from app.services.viva import (
    VivaError,
    answer_session,
    create_session,
    end_session,
    hint_for_session,
    skip_question,
)

router = APIRouter(prefix="/viva", tags=["viva"])


def _turn_out(turn: VivaTurn) -> VivaTurnOut:
    return VivaTurnOut(
        id=turn.id,
        ordinal=turn.ordinal,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty or "medium",
        answer_text=turn.answer_text,
        rating=turn.rating,
        feedback=turn.feedback,
        gap=turn.gap,
        hint_used=bool(turn.hint_used),
        # Only expose the hint once the student has revealed it, so the API
        # cannot be used to peek before asking.
        hint=turn.hint if turn.hint_used else None,
        source_locator=turn.source_locator,
        answered_at=turn.answered_at,
    )


def _question(turn: VivaTurn) -> VivaQuestionOut:
    return VivaQuestionOut(
        turn_id=turn.id,
        ordinal=turn.ordinal,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty,  # type: ignore[arg-type]
        source_locator=turn.source_locator,
        hint_used=turn.hint_used,
    )


async def _turns(session: AsyncSession, viva_id: int) -> list[VivaTurn]:
    return list(
        (
            await session.execute(
                select(VivaTurn)
                .where(VivaTurn.session_id == viva_id)
                .order_by(VivaTurn.ordinal)
            )
        )
        .scalars()
        .all()
    )


@router.post("", response_model=VivaSessionOut, status_code=status.HTTP_201_CREATED)
async def start(
    body: VivaCreate,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> VivaSessionOut:
    try:
        viva, turn = await create_session(
            session,
            client,
            document_id=body.document_id,
            topic=body.topic,
            difficulty=body.difficulty,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VivaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return VivaSessionOut(
        **VivaSessionSummary.model_validate(viva).model_dump(),
        question=_question(turn),
        max_turns=get_settings().viva_max_turns,
    )


@router.get("", response_model=VivaListResponse)
async def list_sessions(
    session: AsyncSession = Depends(get_session),
) -> VivaListResponse:
    sessions = list(
        (
            await session.execute(
                select(VivaSession).order_by(VivaSession.started_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return VivaListResponse(
        sessions=[VivaSessionSummary.model_validate(item) for item in sessions]
    )


@router.get("/{viva_id}", response_model=VivaSessionDetail)
async def get_session_detail(
    viva_id: int, session: AsyncSession = Depends(get_session)
) -> VivaSessionDetail:
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise HTTPException(status_code=404, detail="Viva session not found.")
    turns = await _turns(session, viva_id)
    return VivaSessionDetail(
        **VivaSessionSummary.model_validate(viva).model_dump(),
        turns=[_turn_out(turn) for turn in turns],
        report=viva.report,
    )


@router.post("/{viva_id}/answer", response_model=VivaAnswerResponse)
async def answer(
    viva_id: int,
    body: VivaAnswerRequest,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> VivaAnswerResponse:
    try:
        turn, next_turn, report = await answer_session(
            session, client, viva_id, body.answer
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VivaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    viva = await session.get(VivaSession, viva_id)
    return VivaAnswerResponse(
        feedback=VivaFeedbackOut(
            rating=turn.rating,  # type: ignore[arg-type]
            feedback=turn.feedback or "",
            gap=turn.gap or "",
        ),
        next_question=_question(next_turn) if next_turn else None,
        session_status=viva.status if viva else "completed",
        report=report,
    )


@router.post("/{viva_id}/hint", response_model=VivaHintResponse)
async def hint(
    viva_id: int, session: AsyncSession = Depends(get_session)
) -> VivaHintResponse:
    try:
        hint_text = await hint_for_session(session, viva_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VivaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return VivaHintResponse(hint=hint_text)


@router.post("/{viva_id}/skip", response_model=VivaSkipResponse)
async def skip(
    viva_id: int,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> VivaSkipResponse:
    try:
        next_turn, report = await skip_question(session, client, viva_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VivaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    viva = await session.get(VivaSession, viva_id)
    return VivaSkipResponse(
        next_question=_question(next_turn) if next_turn else None,
        session_status=viva.status if viva else "completed",
        report=report,
    )


@router.post("/{viva_id}/end", response_model=VivaReportResponse)
async def end(
    viva_id: int,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> VivaReportResponse:
    try:
        report = await end_session(session, client, viva_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except VivaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return VivaReportResponse(session_status="completed", report=report)


@router.delete("/{viva_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    viva_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise HTTPException(status_code=404, detail="Viva session not found.")
    await session.delete(viva)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
