/* Prototype theme switcher — prototype-scoped script.

   Sets the `data-theme` attribute on <html> so daisyUI's CSS
   variables re-apply without a page reload. The default theme is
   set explicitly in partials/head.html (`data-theme="light"`) and
   persisted in localStorage under `prototype-theme`; the saved
   choice is restored on load. No API calls, no main-SPA code. */
(function () {
  'use strict';

  var STORAGE_KEY = 'prototype-theme';
  var DEFAULT_THEME = 'light';
  var THEMES = ['light', 'corporate', 'dark', 'dracula', 'nord', 'synthwave'];

  function applyTheme(theme, select) {
    if (THEMES.indexOf(theme) === -1) {
      theme = DEFAULT_THEME;
    }
    document.documentElement.setAttribute('data-theme', theme);
    if (select) {
      select.value = theme;
    }
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch (err) {
      // localStorage may be unavailable (private mode); theme still
      // applies for this page load — log for diagnosis, keep going.
      console.debug('theme: could not persist choice', err);
    }
  }

  function savedTheme() {
    try {
      return window.localStorage.getItem(STORAGE_KEY);
    } catch (err) {
      console.debug('theme: could not read saved choice', err);
      return null;
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    var select = document.getElementById('prototype-theme-select');
    if (!select) {
      return;
    }
    var theme = savedTheme() ||
      document.documentElement.getAttribute('data-theme') ||
      DEFAULT_THEME;
    applyTheme(theme, select);
    select.addEventListener('change', function () {
      applyTheme(select.value, null);
    });
  });
})();