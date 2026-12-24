/**
 * The film on the first page ("What is SciTeX?", landing_story_film.html).
 *
 * Without this file it is an ordinary player with its poster. Here it plays
 * quietly, in a loop, while it is in view, until the visitor asks for the sound
 * or stops it. It does not start by itself when the visitor wants less motion or
 * saves data. Nothing but the poster is loaded before it plays.
 */
const film = document.querySelector("[data-story-film]");
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches || navigator.connection?.saveData;

if (film) {
  const video = film.querySelector("video");
  const play = film.querySelector("[data-story-film-play]");
  const pause = film.querySelector("[data-story-film-pause]");
  const icon = pause.querySelector("i");
  const names = { pause: pause.getAttribute("aria-label"), resume: pause.dataset.resume };
  let stopped = false;

  const withSound = () => {
    video.controls = true;
    video.loop = false;
    video.muted = false;
    video.currentTime = 0;
    play.hidden = pause.hidden = true;
    watcher?.disconnect();
    video.play();
    video.focus();
  };
  const toggle = () => {
    stopped = !video.paused;
    if (stopped) video.pause();
    else video.play();
  };
  const show = () => {
    icon.className = `fa-solid fa-${video.paused ? "play" : "pause"}`;
    pause.setAttribute("aria-label", video.paused ? names.resume : names.pause);
  };

  play.hidden = false;
  play.addEventListener("click", withSound);

  let watcher = null;
  if (!calm && "IntersectionObserver" in window) {
    video.controls = false;
    video.muted = true;
    video.loop = true;
    video.tabIndex = 0;
    video.addEventListener("play", show);
    video.addEventListener("pause", show);
    // the browser may refuse to start it: then it is an ordinary player again
    const refused = () => {
      if (!video.muted || stopped) return;
      video.controls = true;
      pause.hidden = true;
    };
    pause.hidden = false;
    pause.addEventListener("click", toggle);
    video.addEventListener("click", () => { if (!video.controls) toggle(); });
    video.addEventListener("keydown", (event) => {
      if (video.controls || ![" ", "k", "Enter"].includes(event.key)) return;
      event.preventDefault();
      toggle();
    });
    watcher = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !stopped) video.play().catch((error) => { if (error.name === "NotAllowedError") refused(); });
      else if (!entry.isIntersecting) video.pause();
    }, { threshold: 0.5 });
    watcher.observe(video);
  }
}
