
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
  const providerParam = params.get('provider');
  const selectedProvider = Object.hasOwn(providers, providerParam) ? providerParam : null;
  const providerLabel = providers[selectedProvider]?.label || 'mạng xã hội';
  const oauthError = params.get('auth') === 'error';
  const reason = params.get('result');
  const continueLink = oauthError && form.dataset.type === 'login' && !linkMode
    && selectedProvider && ['link_required', 'sign_in_required'].includes(reason);

  function showOAuthMessage(text, type) {
    const box = document.getElementById('message');
    box.className = `alert alert-${type} mt-3`;
    box.textContent = text;
  }

  if (linkMode) {
    form.hidden = true;
    document.getElementById('auth-heading').textContent = 'Liên kết đăng nhập';
    document.querySelector('[data-auth-divider]').classList.add('d-none');
    document.querySelectorAll('[data-hide-when-linking]').forEach(element => { element.hidden = true; });
    if (selectedProvider) {
      showOAuthMessage(`Bấm “Liên kết ${providerLabel}” rồi chọn lại tài khoản bạn muốn liên kết.`, 'info');
    }
  }

  const oauthButtons = document.querySelectorAll('[data-oauth-provider]');
  for (const button of oauthButtons) {
    const provider = button.dataset.oauthProvider;
    if (!Object.hasOwn(providers, provider)) continue;
    const { label, origin } = providers[provider];
    if (linkMode) button.querySelector('[data-oauth-label]').textContent = `Liên kết ${label}`;

    button.addEventListener('click', async () => {
      oauthButtons.forEach(option => { option.disabled = true; });
      showOAuthMessage(`Đang kết nối đến ${label}…`, 'info');
      try {
        if (linkMode && !(await API.sessionReady)) {
          window.location.replace(`login.html?auth=error&result=sign_in_required&provider=${provider}`);
          return;
        }
        const endpoint = linkMode ? 'link' : 'url';
        const data = await API.request(`/auth/${provider}/${endpoint}`, {
          method: linkMode ? 'POST' : 'GET',
          auth: linkMode,
        });
        const url = new URL(data.auth_url);
        if (url.origin !== origin || url.username || url.password) {
          throw new Error(`Đường dẫn đăng nhập ${label} không hợp lệ.`);
        }
        window.location.assign(url.href);
      } catch (error) {
        showOAuthMessage(error.message || `Không thể kết nối đến ${label}.`, 'danger');
        oauthButtons.forEach(option => { option.disabled = false; });
      }
    });
  }

  if (oauthError) {
    const messages = {
      link_required: `Email từ ${providerLabel} đã thuộc một tài khoản DaNangGuide. Đăng nhập bằng email và mật khẩu của tài khoản đó để liên kết. Nếu chưa có mật khẩu, hãy liên hệ quản trị viên để xác minh quyền sở hữu.`,
      sign_in_required: `Đăng nhập vào tài khoản DaNangGuide hiện có để tiếp tục liên kết ${providerLabel}.`,
      link_conflict: 'Không thể liên kết. Tài khoản này hoặc định danh mạng xã hội đã được liên kết.',
      email_required: 'Facebook không cung cấp email nên chưa thể tạo tài khoản mới. Bạn có thể dùng Google, đăng ký bằng email hoặc liên kết Facebook với tài khoản DaNangGuide hiện có.',
      cancelled: `Bạn đã hủy đăng nhập bằng ${providerLabel}. Bạn có thể thử lại.`,
    };
    const message = Object.hasOwn(messages, reason)
      ? messages[reason]
      : `Đăng nhập ${providerLabel} không thành công. Vui lòng thử lại.`;
    showOAuthMessage(message, continueLink ? 'info' : 'danger');
    if (!continueLink) {
      for (const key of ['auth', 'provider', 'result']) params.delete(key);
      const query = params.toString();
      window.history.replaceState({}, '', window.location.pathname + (query ? `?${query}` : ''));
    }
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

        window.location.href = continueLink
          ? `login.html?link=1&provider=${selectedProvider}`
          : 'index.html';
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
