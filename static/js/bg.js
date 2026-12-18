(function () {
  "use strict";
  document.addEventListener("DOMContentLoaded", function () {
    var box = document.getElementById("bg-slideshow");
    if (!box) return;
    var slides = Array.prototype.slice.call(box.querySelectorAll(".bg-slide"));
    if (slides.length < 2) return;
    // Shuffle slide order.
    for (var i = slides.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var tmp = slides[i];
      slides[i] = slides[j];
      slides[j] = tmp;
    }
    // Re-apply animation delays based on new order and reorder DOM.
    slides.forEach(function (slide, idx) {
      slide.style.animationDelay = (idx * 8) + "s, 0s";
      box.appendChild(slide);
    });
  });
})();