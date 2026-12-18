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
    if (slides.length < 2) return;
    window.setInterval(function () {
      slides[idx].classList.remove("is-active");
      idx = (idx + 1) % slides.length;
      slides[idx].classList.add("is-active");
    }, 6000);
  });
})();