/* Prototype icon helper — thin wrapper around the vendored Heroicons
   outline sprite (static/svg/vendor/heroicons-24-outline.svg). The
   sprite's symbols use currentColor, so icons inherit the daisyUI text
   color and every theme automatically.

   Usage: protoIcon('paper-clip', 'h-5 w-5') returns the <svg> markup
   string; set it via innerHTML on the button that needs the icon.
   Icon-only buttons must also carry aria-label + title for
   accessibility. Prototype-scoped; the main SPA does not load this. */
(function () {
  'use strict';

  var SPRITE = '/svg/vendor/heroicons-24-outline.svg';

  window.protoIcon = function (name, cls) {
    return '<svg xmlns="http://www.w3.org/2000/svg" class="' + (cls || 'h-5 w-5')
      + '" aria-hidden="true"><use href="' + SPRITE + '#outline-' + name
      + '"></use></svg>';
  };
})();
