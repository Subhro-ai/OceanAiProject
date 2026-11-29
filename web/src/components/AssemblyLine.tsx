import { useEffect, useRef } from "react";
import gsap from "gsap";
import { reducedMotion } from "../lib/motion";

export const STAGES = [
  { key: "intake", name: "Interview", text: "Reads the brief and the folder, asks at most five questions, writes the requirements." },
  { key: "groundability", name: "Ground", text: "Checks every requested topic against the documents. Gaps become refusals, not guesses." },
  { key: "generate", name: "Generate", text: "Writes the prompt, picks chunking and retrieval, attaches only the tools the brief needs." },
  { key: "evals", name: "Examine", text: "Generates its own test set from the documents and throws out cases it can't verify." },
  { key: "baseline", name: "Judge", text: "Scores every answer: facts, grounding, refusals. The judge's claims get checked too." },
  { key: "fix", name: "Fix", text: "Sorts failures into four causes and changes one thing per cause. Up to three rounds." },
  { key: "done", name: "Report", text: "Ships the agent with its scorecard, its holdout score and what still fails." },
];

export default function AssemblyLine() {
  const ref = useRef<HTMLOListElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || reducedMotion()) return;
    const ctx = gsap.context(() => {
      gsap.fromTo(
        ".line-rail-fill",
        { scaleX: 0 },
        { scaleX: 1, ease: "none", scrollTrigger: { trigger: el, start: "top 80%", end: "bottom 45%", scrub: 0.6 } },
      );
      gsap.from(".line-stage", {
        y: 28,
        opacity: 0,
        duration: 0.9,
        ease: "power4.out",
        stagger: 0.07,
        scrollTrigger: { trigger: el, start: "top 82%", once: true },
      });
    }, el);
    return () => ctx.revert();
  }, []);

  return (
    <ol className="line" ref={ref} aria-label="What the factory does">
      <div className="line-rail" aria-hidden>
        <div className="line-rail-fill" />
      </div>
      {STAGES.map((s, i) => (
        <li className="line-stage" key={s.key}>
          <span className="mono line-num">{String(i + 1).padStart(2, "0")}</span>
          <h3 className="line-name">{s.name}</h3>
          <p className="line-text">{s.text}</p>
        </li>
      ))}
    </ol>
  );
}
