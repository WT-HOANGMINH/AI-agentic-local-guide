(() => {
  document.addEventListener('DOMContentLoaded', async () => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('auth') !== 'success') return;

    const user = await (API.sessionReady || API.getProfile().catch(() => null));
    const activeSession = user && API._cookieAuthenticated;
    const providerLabels = { google: 'Google', facebook: 'Facebook' };
    const providerName = params.get('provider');
    const provider = Object.hasOwn(providerLabels, providerName)
      ? providerLabels[providerName]
      : 'mạng xã hội';

    const main = document.querySelector('main');
    if (main) {
      const message = document.createElement('div');
      message.className = activeSession ? 'alert alert-success mt-3' : 'alert alert-warning mt-3';
      message.setAttribute('role', 'status');
      if (!activeSession) {
        message.textContent = 'Chưa thể xác minh phiên đăng nhập. Vui lòng thử lại.';
      } else if (params.get('result') === 'linked') {
        message.textContent = `Đã liên kết ${provider} với tài khoản ${user.name}.`;
      } else {
        message.textContent = `Đăng nhập ${provider} thành công. Xin chào ${user.name}.`;
      }
      main.prepend(message);
    }

    for (const key of ['auth', 'provider', 'result']) params.delete(key);
    const query = params.toString();
    const cleanUrl = window.location.pathname + (query ? '?' + query : '') + window.location.hash;
    window.history.replaceState({}, '', cleanUrl);
  });
})();
