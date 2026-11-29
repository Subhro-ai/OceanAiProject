import { useEffect } from "react";
import { Link, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import Home from "./pages/Home";
import Build from "./pages/Build";
import Run from "./pages/Run";
import Chat from "./pages/Chat";
import NotFound from "./pages/NotFound";
import { STATIC } from "./lib/api";
import { scrollToTop, startSmoothScroll } from "./lib/motion";

export default function App() {
  const { pathname } = useLocation();
  const nav = useNavigate();

  useEffect(() => startSmoothScroll(), []);
  useEffect(() => scrollToTop(), [pathname]);

  return (
    <>
      <header className="masthead">
        <Link to="/" className="wordmark" aria-label="ForgeAI home">
          <span className="wordmark-glyph" aria-hidden>F</span>
          Forge<span className="serif">AI</span>
        </Link>
        <nav className="masthead-nav">
          <NavLink to="/" end>
            Runs
          </NavLink>
          {STATIC ? (
            <a
              href="#start"
              onClick={(e) => {
                // hash routing owns the fragment here, so scroll by hand
                e.preventDefault();
                nav("/");
                setTimeout(() => document.getElementById("start")?.scrollIntoView(), 250);
              }}
            >
              Run it
            </a>
          ) : (
            <a href="/#start">New run</a>
          )}
          <a href="https://github.com/Subhro-ai/OceanAiProject" target="_blank" rel="noreferrer">
            Source
          </a>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/build/:job" element={<Build />} />
          <Route path="/runs/:name" element={<Run />} />
          <Route path="/runs/:name/chat" element={<Chat />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <footer className="colophon">
        <span className="label">ForgeAI</span>
        <span className="label">Agents built, tested and reported on small open models</span>
      </footer>
    </>
  );
}
