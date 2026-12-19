(function () {
  "use strict";
  document.addEventListener("DOMContentLoaded", function () {
    var box = document.getElementById("bg-slideshow");
    if (!box) return;
    var slides = Array.prototype.slice.call(box.querySelectorAll(".bg-slide"));
    if (slides.length < 1) return;
    // Shuffle slide order.
    for (var i = slides.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var tmp = slides[i]; slides[i] = slides[j]; slides[j] = tmp;
    }
    slides.forEach(function (s) { box.appendChild(s); });
    var idx = 0;
    slides[idx].classList.add("is-active");
    // Respect users who prefer less motion: show one static background.
    var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var smallScreen = window.innerWidth < 768;
    if (smallScreen && slides.length > 1) {
      // Keep one static background on phones to save bandwidth and memory.
      for (var k = 1; k < slides.length; k++) { slides[k].remove(); }
      slides = Array.prototype.slice.call(box.querySelectorAll(".bg-slide"));
    }
    if (slides.length < 2 || reduceMotion || smallScreen) return;
    var timer = null;
    function start() {
      if (timer) return;
      timer = window.setInterval(function () {
        slides[idx].classList.remove("is-active");
        idx = (idx + 1) % slides.length;
        slides[idx].classList.add("is-active");
      }, 6000);
    }
    function stop() {
      if (timer) { window.clearInterval(timer); timer = null; }
    }
    start();
    // Pause the slideshow when the tab is hidden to save CPU and battery.
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { stop(); } else { start(); }
    });
  });
})();
