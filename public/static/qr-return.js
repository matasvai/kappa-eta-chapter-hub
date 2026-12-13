// Keep the room code out of request URLs and logs. A tab can carry it
// across sign-in only for this meeting, for at most one check-in window.
(() => {
  const path = document.querySelector('input[name=next]')?.value || location.pathname;
  if (!/^\/meeting\/\d+\/qr-check-in$/.test(path)) return;
  const key = 'chapter-check-in';
  let code = location.hash.match(/^#code=([A-F0-9]{12})$/)?.[1];
  if (code) history.replaceState(null, '', location.pathname + location.search);
  try {
    if (location.pathname === '/login') {
      if (code) sessionStorage.setItem(key, JSON.stringify({path,code,until:Date.now()+600000}));
      return;
    }
    const saved = JSON.parse(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
    if (!code && saved?.path === path && saved.until > Date.now()) code = saved.code;
  } catch {
    // The manual code still works if the browser blocks tab storage.
  }
  const field = document.querySelector('input[name=code]');
  if (field && code && /^[A-F0-9]{12}$/.test(code)) field.value = code;
})();
