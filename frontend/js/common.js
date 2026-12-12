
/* =========================================
   DA NANG GUIDE - COMMON JAVASCRIPT
========================================= */

// ===== HAM TIEN ICH =====

const $ = sel => document.querySelector(sel);
const $$ = sel => [...document.querySelectorAll(sel)];

const esc = s => String(s ?? '').replace(
  /[&<>"']/g,
  c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  }[c])
);


// ===== HIEN THI THONG BAO =====

function flash(message, type = 'danger', target = '#message') {
  const box = $(target);

  if (box) {
    box.innerHTML = `
      <div class="alert alert-${type}" role="alert">
        ${esc(message)}
      </div>
    `;

    box.scrollIntoView({
      behavior: 'smooth',
      block: 'nearest'
    });
  }
}


// ===== KIEM TRA DANG NHAP =====



async function protect() {

  // 1. Neu dang chay che do Demo
  if (window.LOCAL_GUIDE_CONFIG?.USE_MOCK) {

    if (API.isLogged()) {
      return true;
    }

    window.location.replace("login.html");
    return false;
  }

  // 2. Kiem tra dang nhap voi Backend
  try {

    // API.getProfile() goi /auth/me bang JWT
    const user = await API.getProfile();

    if (user) {
      console.log("Dang nhap thanh cong:", user.name);
      return true;
    }

  } catch (error) {
    console.error(
      "Loi xac minh tai khoan:",
      error
    );
  }

  // 3. Chua dang nhap hoac token khong hop le
  window.location.replace("login.html");

  return false;
}

// =========================================
// ANH DIA DIEM
// =========================================

const placeImages = {
  "Cầu Rồng": "images/caurong.jpg",
  "Bãi biển Mỹ Khê": "images/bien-my-khe-da-nang.jpg",
  "Ngũ Hành Sơn": "images/nguhanhson.jpg",
  "Bán đảo Sơn Trà": "images/Ban-dao-son-tra.jpg",
  "Bảo tàng Điêu khắc Chăm": "images/bao-tang-dieu-khac-cham.jpg",
  "Chợ Hàn": "images/chohan.jpg",
  "Cầu Tình Yêu": "images/cautinhyeu.webp",
  "Đỉnh Bàn Cờ": "images/dinhbanco.jpg",
  "Ghềnh Bàng": "images/ghenhbang.jpg",
  "Bãi Bụt": "images/baibut.webp",
  "Mũi Nghê": "images/Muinghe.webp",
  "Hải đăng Tiên Sa": "images/haidangtiensa.jpg",
  "Nhất Lâm Thủy Trang Trà": "images/nhatlamthuytrangtra.jpg",
  "Cầu vòm Đồn Cả": "images/cauvomdonca.jpg",
  "Thác Ba Đờ Phọt": "images/thacbadophot.jpg",
  "Hồ Hòa Trung": "images/hohoatrung.jpg",
  "Giếng Trời": "images/giengtroi.webp",
  "Bãi Rạn Nam Ô": "images/rannamo.webp",
  "Rừng thông Bồ Bồ": "images/rungthongbobo.jpg",
  "Thánh địa Mỹ Sơn": "images/thanhdiamyson.jpg",
  "Công viên Văn hóa Ấn Tượng Hội An": "images/congvienantuonghoian.jpg",
  "Sun World Bà Nà Hills và Cầu Vàng": "images/banahillscauvang.jpg",
  "Chùa Linh Ứng Sơn Trà": "images/chualinhung.jpg",
  "Bãi biển Non Nước": "images/baibiennonnuoc.jpg",
  "Nhà thờ Chính tòa Đà Nẵng": "images/nhathochinhtoa.webp",
  "Làng đá mỹ nghệ Non Nước": "images/langdanonnuoc.jpg",
  "Đèo Hải Vân": "images/deohaivan.jpg",
  "Phố cổ Hội An": "images/phocohoian.jpg",
  "Chùa Cầu Hội An": "images/chuacauhoian.webp",
  "Rừng dừa Bảy Mẫu": "images/rungduabaymau.jpg",
  "Biển An Bàng": "images/bienanbang.jpg",
  "Làng gốm Thanh Hà": "images/langgomthanhha.webp",
  "Làng rau Trà Quế": "images/langrautraque.jpg",
  "Bánh xèo Bà Dưỡng": "images/banhxeobaduong.jpg",
  "Mì Quảng Bà Mua": "images/miquangbamua.jpg",
  "Bánh tráng cuốn thịt heo Trần": "images/banhtrangcuonthitheo.jpg",
  "Bún chả cá Nguyễn Chí Thanh": "images/bunchacanguyenchithanh.jpg",
  "Bánh mì Phượng": "images/banhmiphuong.jpg",
  "Cao lầu Thanh": "images/caolauthanh.jpg",
  "Cơm gà Bà Buội": "images/comgababuoi.jpg",
  "Cộng Cà Phê Bạch Đằng": "images/congcaphebachdang.jpg",
  "Hội An Roastery": "images/hoianroastery.jpg",
  "Faifo Coffee": "images/faifocoffee.webp",
  "Trình Cà Phê": "images/trinhcaphe.jpg",
  "Wonderlust Danang": "images/wonderlustdanang.jpg",
  "Chợ Cồn": "images/chocon.jpg",
  "Chợ đêm Sơn Trà": "images/chodemsontra.jpg",
  "Chợ Hội An": "images/chohoian.jpg",
  "Chợ đêm Hội An": "images/chodemhoian.jpg",

};

const placeImageAliases = {
  'Bãi Biển Nam Ô': 'Bãi Rạn Nam Ô',
  'Bãi Biển Mỹ Khê': 'Bãi biển Mỹ Khê',
  'Bãi biển Nam Ô': 'Bãi Rạn Nam Ô',
  'Bãi Bụt Sơn Trà': 'Bãi Bụt',
  'Bảo tàng Điêu khắc Chăm': 'Bảo tàng Điêu khắc Chăm',
  'Cầu Rồng Đà Nẵng': 'Cầu Rồng',
  'Cầu Tình Yêu Đà Nẵng': 'Cầu Tình Yêu',
  'Cầu vòm Đồn Cả': 'Cầu vòm Đồn Cả',
  'Chợ Hàn': 'Chợ Hàn',
  'Đỉnh Bàn Cờ': 'Đỉnh Bàn Cờ',
  'Ghềnh Bàng': 'Ghềnh Bàng',
  'Hồ Hòa Trung': 'Hồ Hòa Trung',
  'Mũi Nghê': 'Mũi Nghê',
  'Ngọn Thủy Sơn (Ngũ Hành Sơn)': 'Ngũ Hành Sơn',
  'Thánh địa Mỹ Sơn': 'Thánh địa Mỹ Sơn',
  'Bán đảo Sơn Trà': 'Bán đảo Sơn Trà'
};



// Lay anh dua theo ten dia diem
function getPlaceImage(p) {
  if (p.image) return p.image;

  const name = String(p.name || '').trim();
  const imageName = placeImageAliases[name] || name;
  return placeImages[imageName] || "";
}


// =========================================
// THANH DIEU HUONG - NAVBAR
// =========================================

function renderNav() {

  const currentPage =
    location.pathname.split('/').pop() || 'index.html';

  const host = $('#site-nav');
  if (!host) return;

  const links = [
    ['index.html', 'Trang chủ'],
    ['places.html', 'Địa điểm'],
    ['recommendations.html', 'Gợi ý'],
    ['map.html', 'Bản đồ'],
    ['chat.html', 'Chat AI']
  ];

  host.innerHTML = `
    <nav class="navbar navbar-expand-lg travel-navbar">
      <div class="container">

        <!-- LOGO -->
        <a class="navbar-brand travel-brand" href="index.html">
          <span class="travel-logo">
            <svg
              width="25"
              height="25"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.7"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="9"></circle>
              <path d="m15.5 8.5-2 5-5 2 2-5 5-2z"></path>
            </svg>
          </span>

          <span class="travel-brand-text">
            <strong>DaNang<span>Guide</span></strong>
            <small>EXPLORE DA NANG</small>
          </span>
        </a>

        <!-- MENU MOBILE -->
        <button
          class="navbar-toggler"
          type="button"
          data-bs-toggle="collapse"
          data-bs-target="#navItems"
          aria-controls="navItems"
          aria-expanded="false"
          aria-label="Mở menu"
        >
          <span class="navbar-toggler-icon"></span>
        </button>

        <!-- MENU CHINH -->
        <div class="collapse navbar-collapse" id="navItems">

          <div class="navbar-nav mx-auto travel-links">
            ${links.map(([href, label]) => `
              <a
                class="nav-link ${currentPage === href ? 'active' : ''}"
                href="${href}"
                ${currentPage === href ? 'aria-current="page"' : ''}
              >
                ${label}
              </a>
            `).join('')}
          </div>

          <div class="travel-account" id="account-actions"></div>

        </div>
      </div>
    </nav>
  `;

  renderAccountActions();
}

function renderAccountActions() {
  const actions = $('#account-actions');
  if (!actions) return;

  if (API.isLogged()) {

    actions.innerHTML = `
      <a class="account-greeting" href="login.html?link=1" title="Liên kết đăng nhập Google hoặc Facebook">
        Xin chào, ${esc(API.user()?.name || 'bạn')}
      </a>

      <button
        class="btn btn-outline-primary"
        id="logout"
        type="button"
      >
        Đăng xuất
      </button>
    `;

    $('#logout').onclick = async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await API.logout();
      } catch (error) {
        alert(error.message || 'Không thể đăng xuất. Vui lòng thử lại.');
        button.disabled = false;
      }
    };

  } else {

    actions.innerHTML = `
      <a class="travel-login" href="login.html">
        Đăng nhập
      </a>

      <a
        class="btn btn-primary travel-register"
        href="register.html"
      >
        Đăng ký
      </a>
    `;
  }
}


// =========================================
// FOOTER
// =========================================

function renderFooter() {

  const footer = $('#site-footer');
  if (!footer) return;

  footer.innerHTML = `
    <footer class="footer">
      <div class="container d-flex flex-wrap
                  justify-content-between
                  align-items-center gap-2">

        <span>
          © 2026 DaNang Guide.
          Khám phá Đà Nẵng theo cách của bạn.
        </span>

        <span id="mode-label"></span>
      </div>
    </footer>
  `;

  const label = $('#mode-label');

  if (label) {
    label.textContent = CFG.USE_MOCK
      ? '● DEMO MODE — dữ liệu minh họa'
      : '● API MODE — FastAPI';
  }
}


// =========================================
// HIEN THI THE DIA DIEM CO ANH
// =========================================

function placeCard(p, fav = false, eagerImage = false) {

  // Lay duong dan anh
  const imageUrl = getPlaceImage(p);

  // Kiem tra toa do
  const hasCoordinates =
    p.latitude !== null &&
    p.latitude !== undefined &&
    p.longitude !== null &&
    p.longitude !== undefined &&
    Number.isFinite(Number(p.latitude)) &&
    Number.isFinite(Number(p.longitude));

  const mapUrl = hasCoordinates
    ? `map.html?place=${encodeURIComponent(p.id)}`
    : `https://www.openstreetmap.org/search?query=${
        encodeURIComponent(p.name + ', Đà Nẵng, Việt Nam')
      }`;

  return `
    <article class="card-soft place-card">

      <!-- HINH ANH DIA DIEM -->
      <div class="place-art">

        ${
          imageUrl
            ? `
              <img
                src="${esc(imageUrl)}"
                alt="${esc(p.name)}"
                class="place-image"
                loading="${eagerImage ? 'eager' : 'lazy'}"
                onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';"
              >
              <span
                class="place-fallback"
                style="display:none"
                aria-hidden="true"
              >
                ${esc(p.emoji || '📍')}
              </span>
            `
            : `
              <span class="place-fallback" aria-hidden="true">
                ${esc(p.emoji || '📍')}
              </span>
            `
        }

        <!-- DANH GIA -->
        <span class="badge text-bg-light">
          ${
            p.rating == null
              ? 'Địa điểm mới'
              : '⭐ ' + esc(p.rating)
          }
        </span>

      </div>

      <!-- NOI DUNG -->
      <div class="card-body">

        <span class="tag">
          ${esc(p.category || 'Địa điểm')}
        </span>

        <h5>${esc(p.name)}</h5>

        <p class="small muted mb-2">
          📍 ${esc(p.district || 'Đà Nẵng')}
        </p>

        <p class="muted small">
          ${esc(p.description || '')}
        </p>

        ${
          p.estimated_price_text
            ? `<p class="small place-estimated-price">
                 💰 ${esc(p.estimated_price_text)}
               </p>`
            : ''
        }

        ${
          p.distanceNote
            ? `<p class="small muted">
                 📏 ${esc(p.distanceNote)}
               </p>`
            : ''
        }

        <!-- CAC NUT CHUC NANG -->
        <div class="d-flex gap-2 flex-wrap">

          <a
           class="btn btn-sm btn-primary"
          href="place.html?id=${encodeURIComponent(p.id)}"
          >
          Chi tiết
          </a>

          <a
            class="btn btn-sm btn-outline-primary"
            href="${mapUrl}"
            ${!hasCoordinates
              ? 'target="_blank" rel="noopener noreferrer"'
              : ''}
          >
            ${hasCoordinates ? 'Xem bản đồ' : 'Tra vị trí'}
          </a>

          ${
            API.isLogged()
              ? `
                <button
                  type="button"
                  data-favorite="${esc(p.id)}"
                  class="btn btn-sm ${
                    fav ? 'btn-primary' : 'btn-outline-secondary'
                  }"
                >
                  ${fav ? '♥ Đã lưu' : '♡ Yêu thích'}
                </button>

                <button
                  type="button"
                  data-add="${esc(p.id)}"
                  class="btn btn-sm btn-outline-secondary"
                >
                  + Lịch trình
                </button>
              `
              : ''
          }

        </div>
      </div>
    </article>
  `;
}


// =========================================
// XU LY YEU THICH VA LICH TRINH
// =========================================

function markItineraryButton(button, added) {
  if (!button) return;

  button.textContent = added
    ? '✓ Đã thêm'
    : '+ Lịch trình';

  button.classList.toggle('btn-success', added);
  button.classList.toggle('btn-outline-secondary', !added);

  button.disabled = added;
}

// Cap nhat trang thai cac nut khi tai danh sach
async function syncItineraryButtons(container) {
  if (!container || !API.isLogged()) return;

  const buttons = container.querySelectorAll('[data-add]');
  if (!buttons.length) return;

  try {
    const ids = await API.itinerary();
    const savedIds = new Set(ids.map(Number));

    buttons.forEach(button => {
      const id = Number(button.dataset.add);

      markItineraryButton(
        button,
        savedIds.has(id)
      );
    });

  } catch (error) {
    console.warn(
      'Khong the tai trang thai lich trinh:',
      error
    );
  }
}
async function wirePlaceActions(container) {

  container.addEventListener('click', async event => {

    const favoriteButton =
      event.target.closest('[data-favorite]');

    const addButton =
      event.target.closest('[data-add]');

    try {

      if (favoriteButton) {

        const id = Number(favoriteButton.dataset.favorite);

        await API.toggleFavorite(id);

        const wasSaved =
          favoriteButton.textContent.includes('Đã lưu');

        favoriteButton.textContent = wasSaved
          ? '♡ Yêu thích'
          : '♥ Đã lưu';

        favoriteButton.classList.toggle('btn-primary');
        favoriteButton.classList.toggle('btn-outline-secondary');
      }


if (addButton) {

  if (addButton.disabled) return;

  addButton.disabled = true;

  try {
    const ids = await API.itinerary();
    const id = Number(addButton.dataset.add);

    const alreadyAdded = ids.some(
      savedId => Number(savedId) === id
    );

    if (alreadyAdded) {
      markItineraryButton(addButton, true);
      flash('Địa điểm đã có trong lịch trình.', 'info');
      return;
    }

    await API.saveItinerary([...ids, id]);

    // Doi nut sang mau xanh sau khi luu thanh cong
    markItineraryButton(addButton, true);

    flash(
      'Đã thêm vào lịch trình thành công!',
      'success'
    );

  } catch (error) {
    addButton.disabled = false;

    flash(
      error.message || 'Không thể thêm vào lịch trình.'
    );
  }
}

    } catch (error) {
      flash(error.message);
    }
  });
}


// =========================================
// KHOI TAO WEBSITE
// =========================================

document.addEventListener('DOMContentLoaded', () => {
  renderNav();
  renderFooter();
  API.sessionReady = API.getProfile().catch(() => null).then(user => {
    renderAccountActions();
    return user;
  });

  if (!location.pathname.endsWith('/chat.html')) {
    const loadScript = (src) => new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[src^="${src.split('?')[0]}"]`);
      if (existing) {
        resolve();
        return;
      }
      const script = document.createElement('script');
      script.src = `${src}?v=chat-widget-layout-3`;
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Không tải được ${src}`));
      document.body.appendChild(script);
    });

    const streamStyles = document.createElement('link');
    streamStyles.rel = 'stylesheet';
    streamStyles.href = 'css/chat-stream.css?v=ocean-blue-2';
    document.head.appendChild(streamStyles);

    loadScript('js/ai-chat.js')
      .then(() => loadScript('js/chat-stream.js'))
      .then(() => loadScript('js/chat-widget.js'))
      .then(() => {
        if (!window.DGChat) {
          console.error('Không khởi tạo được chat streaming.');
          return;
        }
        window.DGChat.init({
          messages: '#dgfw-messages',
          input: '#dgfw-input',
          send: '#dgfw-send',
          chips: '#dgfw-suggestions',
          userClass: 'dgfw-message dgfw-user',
          botClass: 'dgfw-message dgfw-assistant',
        });
        if (window.DGChatWidget) {
          window.DGChatWidget.refreshHistory();
        }
      })
      .catch(error => console.error(error.message));
  }
});
