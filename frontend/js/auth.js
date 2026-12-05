
/* =====================================
   DA NANG GUIDE - AUTHENTICATION
   Dang nhap va dang ky bang Email
===================================== */

document.addEventListener('DOMContentLoaded', () => {

  // =====================================
  // 1. LAY FORM DANG NHAP / DANG KY
  // =====================================

  const form = $('#auth-form');

  // Neu trang khong co form thi dung
  if (!form) {
    return;
  }

  const params = new URLSearchParams(window.location.search);
  const linkMode = form.dataset.type === 'login' && params.get('link') === '1';
  const providers = {
    google: { label: 'Google', origin: 'https://accounts.google.com' },
    facebook: { label: 'Facebook', origin: 'https://www.facebook.com' },
  };
  const showOAuthMessage = (text, type) => {
    const box = document.getElementById('message');
    box.className = `alert alert-${type} mt-3`;
    box.textContent = text;
  };

  if (linkMode) {
    form.hidden = true;
    document.getElementById('auth-heading').textContent = 'Liên kết đăng nhập';
    document.querySelector('.auth-divider').classList.add('d-none');
    document.querySelectorAll('[data-hide-when-linking]').forEach(el => { el.hidden = true; });
  }

  for (const button of document.querySelectorAll('[data-oauth-provider]')) {
    const provider = button.dataset.oauthProvider;
    const { label, origin } = providers[provider];
    if (linkMode) button.querySelector('[data-oauth-label]').textContent = `Liên kết ${label}`;
    button.addEventListener('click', async () => {
      button.disabled = true;
      showOAuthMessage(`Đang kết nối đến ${label}…`, 'info');
      try {
        if (linkMode && !(await API.sessionReady)) {
          window.location.replace('login.html?auth=error&result=link_required');
          return;
        }
        const endpoint = linkMode ? 'link' : 'url';
        const data = await API.request(`/auth/${provider}/${endpoint}`, {
          method: linkMode ? 'POST' : 'GET',
          auth: linkMode,
        });
        const url = new URL(data.auth_url);
        if (url.origin !== origin || url.username || url.password) {
          throw new Error(`Đường dẫn OAuth ${label} không hợp lệ.`);
        }
        window.location.assign(url.href);
      } catch (error) {
        showOAuthMessage(error.message || `Không thể kết nối đến ${label}.`, 'danger');
        button.disabled = false;
      }
    });
  }

  if (params.get('auth') === 'error' || params.get('oauth') === 'error') {
    const provider = providers[params.get('provider')]?.label || 'mạng xã hội';
    const reason = params.get('result');
    const message = reason === 'link_required'
      ? 'Hãy đăng nhập vào tài khoản DaNangGuide hiện có, rồi bấm tên tài khoản để liên kết Google hoặc Facebook.'
      : reason === 'link_conflict'
        ? 'Không thể liên kết. Tài khoản này hoặc định danh mạng xã hội đã được liên kết.'
        : `Đăng nhập ${provider} không thành công. Vui lòng thử lại hoặc kiểm tra cấu hình OAuth.`;
    showOAuthMessage(message, 'danger');
    for (const key of ['auth', 'oauth', 'provider', 'result']) params.delete(key);
    const query = params.toString();
    window.history.replaceState({}, '', window.location.pathname + (query ? `?${query}` : ''));
  }

  // =====================================
  // 2. XU LY KHI GUI FORM
  // =====================================

  form.addEventListener('submit', async (event) => {

    // Ngan trang tu dong tai lai
    event.preventDefault();

    // Lay cac thanh phan trong form
    const button = form.querySelector('button[type="submit"]');

    const name = $('#name')?.value.trim() || '';

    const email = $('#email')?.value.trim().toLowerCase() || '';

    const password = $('#password')?.value || '';

    // =====================================
    // 3. KIEM TRA DU LIEU
    // =====================================

    if (!email) {
      flash('Vui lòng nhập email.');
      return;
    }

    if (password.length < 6) {
      flash('Mật khẩu phải có ít nhất 6 ký tự.');
      return;
    }

    // Neu la trang dang ky thi yeu cau ho ten
    if (form.dataset.type === 'register' && !name) {
      flash('Hãy nhập họ tên.');
      return;
    }

    // Chan nhan nut nhieu lan
    if (button) {
      button.disabled = true;
    }

    // =====================================
    // 4. DANG NHAP HOAC DANG KY
    // =====================================

    try {

      if (form.dataset.type === 'register') {

        // Dang ky tai khoan Email
        await API.register(name, email, password);

        // Chuyen den trang dang nhap
        window.location.href = 'login.html?registered=1';

      } else {

        // Dang nhap tai khoan Email
        await API.login(email, password);

        // Chuyen den trang chu
        window.location.href = 'index.html';
      }

    } catch (error) {

      // Hien thi thong bao loi
      flash(
        error.message || 'Có lỗi xảy ra. Vui lòng thử lại.'
      );

    } finally {

      // Mo lai nut sau khi xu ly
      if (button) {
        button.disabled = false;
      }
    }
  });

  // =====================================
  // 5. THONG BAO DANG KY THANH CONG
  // =====================================

  if (params.has('registered')) {
    flash(
      'Tạo tài khoản thành công. Hãy đăng nhập.',
      'success'
    );
  }

});
