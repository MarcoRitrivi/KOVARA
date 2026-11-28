/* KOVARA — interazione minima: lingua IT/EN (contenuto identico, tradotto) e reveal on scroll.
   Nessuna dipendenza, nessuna chiamata di rete. */

(function () {
  "use strict";

  var KEY = "kovara-lang";

  function currentLang() {
    try {
      var saved = window.localStorage.getItem(KEY);
      if (saved === "en" || saved === "it") return saved;
    } catch (e) { /* storage non disponibile: italiano */ }
    return "it";
  }

  function applyLang(lang) {
    document.body.classList.toggle("lang-it", lang === "it");
    document.body.classList.toggle("lang-en", lang === "en");
    document.documentElement.lang = lang;
    var nodes = document.querySelectorAll("[data-it][data-en]");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var text = lang === "en" ? el.getAttribute("data-en") : el.getAttribute("data-it");
      if (text !== null) el.innerHTML = text;
    }
    // alt delle immagini: stessa logica delle coppie IT/EN
    var pics = document.querySelectorAll("img[data-alt-it][data-alt-en]");
    for (var p = 0; p < pics.length; p++) {
      var im = pics[p];
      im.setAttribute("alt", lang === "en" ? im.getAttribute("data-alt-en") : im.getAttribute("data-alt-it"));
    }
    var toggle = document.getElementById("langToggle");
    if (toggle) {
      toggle.setAttribute(
        "title",
        lang === "it" ? "Switch to English" : "Passa all'italiano"
      );
      toggle.setAttribute("aria-label", lang === "it" ? "Switch to English" : "Passa all'italiano");
    }
  }

  function initReveal() {
    var items = document.querySelectorAll(".reveal");
    var force = new URLSearchParams(window.location.search).get("static");
    if (force === "1" || !("IntersectionObserver" in window)) {
      for (var i = 0; i < items.length; i++) items[i].classList.add("in");
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("in");
          io.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    for (var j = 0; j < items.length; j++) io.observe(items[j]);
  }

  document.addEventListener("DOMContentLoaded", function () {
    applyLang(currentLang());

    var toggle = document.getElementById("langToggle");
    if (toggle) {
      toggle.addEventListener("click", function () {
        var next = document.body.classList.contains("lang-en") ? "it" : "en";
        applyLang(next);
        try { window.localStorage.setItem(KEY, next); } catch (e) { /* ignorato */ }
      });
    }

    initReveal();

    // Deep link: ?lang=en apre la pagina in inglese (utile dai link del README).
    var params = new URLSearchParams(window.location.search);
    var forced = params.get("lang");
    if (forced === "en" || forced === "it") {
      applyLang(forced);
      try { window.localStorage.setItem(KEY, forced); } catch (e) { /* ignorato */ }
    }
  });
})();
