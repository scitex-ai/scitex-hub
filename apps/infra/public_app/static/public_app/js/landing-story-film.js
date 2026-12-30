/**
 * The film on the first page ("What is SciTeX?", landing_story_film.html).
 *
 * Without this file it is an ordinary player with its poster. Here it plays
 * quietly, in a loop, while it is in view, until the visitor watches it from the
 * start (with its voice, when there is one: a file of its own, loaded only then)
 * or stops it. It does not start by itself when the visitor wants less motion or
 * saves data. Its beginning, not all of it, is loaded when it is about one screen
 * away, so that it moves at once. For those who want less motion or save data, and
 * without this file, nothing but the poster is loaded before it plays.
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

  const watch = () => {
    if (play.dataset.voice) video.src = play.dataset.voice;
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

  // no bar of the browser over the poster: a click on it, or the button, starts the film
  let quiet = false;
  video.controls = false;
  video.addEventListener("click", () => {
    if (video.controls) return;
    if (quiet) toggle();
    else watch();
  });
  play.hidden = false;
  play.addEventListener("click", watch);

  let watcher = null;
  if (!calm && "IntersectionObserver" in window) {
    quiet = true;
    video.muted = true;
    video.loop = true;
    video.tabIndex = 0;
    video.addEventListener("play", show);
    video.addEventListener("pause", show);
    // the browser may refuse to start it (a phone that saves power): the poster stays
    const refused = () => {
      if (!video.muted || stopped) return;
      quiet = false;
      pause.hidden = true;
    };
    pause.hidden = false;
    pause.addEventListener("click", toggle);
    video.addEventListener("keydown", (event) => {
      if (video.controls || !quiet || ![" ", "k", "Enter"].includes(event.key)) return;
      event.preventDefault();
      toggle();
    });
    watcher = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !stopped) video.play().catch((error) => { if (error.name === "NotAllowedError") refused(); });
      else if (!entry.isIntersecting) video.pause();
    }, { threshold: 0.5 });
    watcher.observe(video);
    const near = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      near.disconnect();
      if (video.preload === "none") video.preload = "metadata";
    }, { rootMargin: "100% 0px" });
    near.observe(video);
  }
}
