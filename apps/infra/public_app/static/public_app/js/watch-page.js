/*
 * The watch page: the video starts by itself after the click in the grid, and
 * the speed buttons. The language buttons belong to demo-video-player.js.
 */
(function () {
  'use strict';

  var video = document.getElementById('demo-video');
  if (!video) {
    return;
  }
  var sound = document.getElementById('watch-sound');
  var speeds = document.querySelectorAll('[data-watch-speed]');

  function showSpeed() {
    speeds.forEach(function (button) {
      var isActive = Number(button.dataset.watchSpeed) === video.playbackRate;
      button.setAttribute('aria-pressed', String(isActive));
    });
  }

  speeds.forEach(function (button) {
    button.addEventListener('click', function () {
      video.playbackRate = Number(button.dataset.watchSpeed);
    });
  });
  video.addEventListener('ratechange', showSpeed);

  var speed = Number(video.dataset.defaultSpeed) || 1;
  // A newly loaded file starts at the default speed.
  video.defaultPlaybackRate = speed;
  video.playbackRate = speed;
  showSpeed();

  sound.addEventListener('click', function () {
    video.muted = false;
  });
  video.addEventListener('volumechange', function () {
    if (!video.muted) {
      sound.hidden = true;
    }
  });

  video.play().catch(function (error) {
    // Some browsers start a video by itself only without its sound.
    if (error.name !== 'NotAllowedError') {
      return;
    }
    video.muted = true;
    video.play().then(
      function () {
        sound.hidden = false;
      },
      function () {
        // Not even silent: the visitor presses play, with sound.
        video.muted = false;
      }
    );
  });
})();
