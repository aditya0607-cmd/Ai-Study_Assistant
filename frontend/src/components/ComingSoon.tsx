import { Icon } from './Icon'

export function ComingSoon({
  phase,
  title,
  description,
  points,
}: {
  phase: string
  title: string
  description: string
  points: string[]
}) {
  return (
    <section className="coming-card" aria-labelledby="coming-title">
      <div className="coming-header">
        <div className="flex flex-wrap items-center gap-3">
          <span className="phase-pill">
            <Icon name="spark" className="h-3.5 w-3.5" aria-hidden="true" />
            {phase}
          </span>
          <span className="coming-caption">Planned next</span>
        </div>
        <h2 id="coming-title" className="coming-title">
          {title}
        </h2>
        <p className="coming-description">
          {description}
        </p>
      </div>
      <div className="coming-points">
        {points.map((point) => (
          <div key={point} className="coming-point">
            <span className="point-mark">
              <Icon name="arrow" className="h-3.5 w-3.5" />
            </span>
            <span>{point}</span>
          </div>
        ))}
      </div>
    </section>
  )
}
