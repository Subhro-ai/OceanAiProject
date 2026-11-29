import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <section className="hero hero-small">
      <p className="label">404</p>
      <h1 className="h1">
        Nothing was forged <em className="serif heat">here.</em>
      </h1>
      <p className="hero-lede">
        The factory would have refused to make this page up. <Link to="/" className="link">Back to the runs</Link>.
      </p>
    </section>
  );
}
