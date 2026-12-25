/**
 * The movement of the first page's story (landing_story.html).
 *
 * The page is complete without this file. Here the long threads grow while one
 * scrolls, the data lead forward to the paper and a light runs back, and the
 * cloth is woven, each once. Nothing moves when the visitor asked for less
 * motion, and everything stands complete when the page is printed.
 */
const story = document.querySelector("[data-landing-story]");
const calm = matchMedia("(prefers-reduced-motion: reduce)");

const LONG_THREADS = ["opening", "reason", "clew", "down", "into", "out"];
const clamp = (value) => Math.max(0, Math.min(1, value));

/** Run *action* when *node* has come into view, once. */
function whenSeen(node, action) {
  const watcher = new IntersectionObserver((entries) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    watcher.disconnect();
    try {
      action();
    } catch (error) {
      complete(); // better without movement than with parts that never appear
      throw error;
    }
  }, { rootMargin: "0px 0px -25% 0px" });
  watcher.observe(node);
}

/** The strokes of the mask that uncovers a thread. */
function strokes(art, name) {
  const thread = art.querySelector(`[data-story-thread="${name}"]`);
  if (!thread) return [];
  return [...art.querySelectorAll(`#${thread.getAttribute("mask").slice(5, -1)} path`)];
}

/** From where to where a stroke goes down the page. (Firefox gives no box inside a mask.) */
function reach(path) {
  const length = path.getTotalLength();
  const heights = [0, 0.25, 0.5, 0.75, 1].map((part) => path.getPointAtLength(length * part).y);
  const y = Math.min(...heights);
  return { y, height: Math.max(...heights) - y };
}

/** Uncover the strokes one after the other. */
function lay(paths, duration, delay = 0) {
  const lengths = paths.map((path) => path.getTotalLength());
  const whole = lengths.reduce((sum, length) => sum + length, 0);
  let start = delay;
  paths.forEach((path, index) => {
    const time = (duration * lengths[index]) / whole;
    path.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: time, delay: start, fill: "backwards" });
    start += time;
  });
}

function growWhileScrolling(art) {
  const threads = LONG_THREADS.map((name) => {
    const paths = strokes(art, name);
    const boxes = paths.map(reach);
    return { paths, boxes };
  });
  let furthest = 0;
  const follow = () => {
    const box = art.getBoundingClientRect();
    const room = document.documentElement.scrollHeight - innerHeight;
    const line = innerHeight * (0.85 + 0.25 * clamp(scrollY / Math.max(1, room)));
    furthest = Math.max(furthest, ((line - box.top) / box.height) * art.viewBox.baseVal.height);
    for (const { paths, boxes } of threads) {
      paths.forEach((path, index) => {
        const { y, height } = boxes[index];
        path.style.strokeDashoffset = 1 - clamp((furthest - y) / Math.max(height, 1));
      });
    }
  };
  addEventListener("scroll", follow, { passive: true });
  addEventListener("resize", follow);
  follow();
}

function forwardAndBack(art) {
  const later = story.querySelectorAll("[data-story-later]");
  const marks = [...story.querySelectorAll("[data-story-same]")].reverse();
  const light = art.querySelector("[data-story-back]");
  const steps = strokes(art, "forward");
  const branch = strokes(art, "branch");
  const hidden = [...later, ...marks];
  hidden.forEach((node) => { node.style.opacity = 0; });
  [...steps, ...branch].forEach((path) => { path.style.strokeDashoffset = 1; });
  whenSeen(later[0], () => {
    [...steps, ...branch].forEach((path) => { path.style.strokeDashoffset = ""; });
    lay(steps, 1800);
    lay(branch, 700, 900);
    later.forEach((node, index) => {
      node.style.opacity = "";
      node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500, delay: 700 + index * 500, fill: "backwards" });
    });
    [...light.children].forEach((path, index) => {
      const delay = 2700 + index * 1100;
      light.style.opacity = 1;
      path.style.opacity = 0;
      path.animate([{ opacity: 1, strokeDashoffset: -1 }, { opacity: 1, strokeDashoffset: 0.3 }], { duration: 1000, delay });
      marks[index].style.opacity = "";
      marks[index].animate(
        [{ opacity: 0, transform: "scale(1.8)" }, { opacity: 1, transform: "none" }],
        { duration: 350, delay: delay + 950, fill: "backwards" },
      );
    });
  });
}

function weave(art) {
  const picks = [...art.querySelectorAll("[data-story-pick]")];
  const after = [art.querySelector("[data-story-turns]"), ...art.querySelectorAll("[data-story-shuttle]")];
  [...picks, ...after].forEach((node) => { node.style.opacity = 0; });
  whenSeen(story.querySelector(".story__tools li"), () => {
    picks.forEach((pick, index) => {
      pick.style.opacity = "";
      const from = index % 2 ? "inset(-20px 0 -20px 100%)" : "inset(-20px 100% -20px 0)";
      pick.animate([{ clipPath: from }, { clipPath: "inset(-20px 0 -20px 0)" }], { duration: 420, delay: index * 90, fill: "backwards", easing: "ease-in-out" });
    });
    after.forEach((node) => {
      node.style.opacity = "";
      node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 700, delay: picks.length * 90, fill: "backwards" });
    });
  });
}

/** Everything as it stands without this file. */
function complete() {
  for (const node of story.querySelectorAll("[style]")) {
    node.style.opacity = "";
    node.style.strokeDashoffset = "";
  }
}

if (story && !calm.matches && "IntersectionObserver" in window) {
  // Only the drawings of the layout that this screen shows move. The others stand complete.
  const shown = [...story.querySelectorAll(".story__art")].filter((node) => node.getBoundingClientRect().height > 0);
  shown.forEach(growWhileScrolling);
  const main = shown.at(-1);
  if (main) {
    forwardAndBack(main);
    weave(main);
  }
  addEventListener("beforeprint", complete);
}
