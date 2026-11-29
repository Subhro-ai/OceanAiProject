import { useCallback } from "react";
import type { Bucket } from "../lib/api";
import { useCountUp } from "../lib/motion";

/** Baseline -> final, with the 95% interval drawn as a bar so nobody reads 79% as exact. */
export function ScoreDelta({ baseline, final, size = "md" }: { baseline: Bucket | null; final: Bucket | null; size?: "md" | "xl" }) {
  const fmt = useCallback((n: number) => `${Math.round(n * 100)}`, []);
  const ref = useCountUp(final?.rate, fmt);
  if (!final) return <span className="label">no score yet</span>;
  const delta = baseline ? Math.round((final.rate - baseline.rate) * 100) : null;
  return (
    <div className={`score score-${size}`}>
      <div className="score-main">
        <span className="score-num mono">
          <span ref={ref}>{fmt(final.rate)}</span>
          <small>%</small>
        </span>
        {delta !== null && (
          <span className={`score-delta mono ${delta > 0 ? "up" : delta < 0 ? "down" : ""}`}>
            {delta > 0 ? "+" : ""}
            {delta} from {Math.round((baseline?.rate ?? 0) * 100)}
          </span>
        )}
      </div>
      <CiBar bucket={final} baseline={baseline} />
    </div>
  );
}

export function CiBar({ bucket, baseline }: { bucket: Bucket; baseline?: Bucket | null }) {
  const [lo, hi] = bucket.ci;
  return (
    <div className="ci" title={`${bucket.passed}/${bucket.n} passed, 95% interval ${Math.round(lo * 100)}-${Math.round(hi * 100)}%`}>
      <div className="ci-track">
        <div className="ci-range" style={{ left: `${lo * 100}%`, width: `${(hi - lo) * 100}%` }} />
        {baseline && <div className="ci-tick ci-base" style={{ left: `${baseline.rate * 100}%` }} />}
        <div className="ci-tick" style={{ left: `${bucket.rate * 100}%` }} />
      </div>
      <span className="label mono">
        {bucket.passed}/{bucket.n} · CI {Math.round(lo * 100)}–{Math.round(hi * 100)}
      </span>
    </div>
  );
}
