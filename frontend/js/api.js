
/*
  DaNang Guide - frontend/js/api.js

  USE_MOCK = true  : Chạy dữ liệu demo
  USE_MOCK = false : Kết nối Backend của Phương
*/

const CFG = window.LOCAL_GUIDE_CONFIG || {
  USE_MOCK: false,
  API_BASE: window.API_BASE_URL || window.location.origin,
  TOKEN_KEY: 'localguide_token'
};

// ================================
// LOCAL STORAGE
// ================================

const store = {
  get(key, fallback = null) {
    try {
      const value = localStorage.getItem(key);

      return value === null
        ? fallback
        : JSON.parse(value);
    } catch {
      return fallback;
    }
  },

  set(key, value) {
    localStorage.setItem(
      key,
      JSON.stringify(value)
    );
  }
};

const delay = () =>
  new Promise(resolve => setTimeout(resolve, 220));

const normalizePlaces = data =>
  Array.isArray(data)
    ? data
    : (data?.places || data?.items || data?.results || []);

// ================================
// DANH MỤC ĐỊA ĐIỂM
// ================================

const CATEGORY_TO_DB = {
  'Tham quan': 'tourist_attraction',
  'Biển': 'tourist_attraction',
  'Thiên nhiên': 'tourist_attraction',
  'Văn hóa': 'tourist_attraction',
  'Ẩm thực': 'restaurant',
  'Quán ăn': 'restaurant',
  'Cà phê': 'cafe',
  'Mua sắm': 'shopping'
};

const CATEGORY_LABEL = {
  tourist_attraction: 'Tham quan',
  restaurant: 'Ẩm thực',
  cafe: 'Cà phê',
  shopping: 'Mua sắm'
};

const CATEGORY_EMOJI = {
  tourist_attraction: '📍',
  restaurant: '🍜',
  cafe: '☕',
  shopping: '🛍️'
};

const TOPIC_WORDS = {
  'Biển': ['biển', 'bãi'],

  'Thiên nhiên': [
    'rừng',
    'núi',
    'đèo',
    'bán đảo',
    'suối',
    'thác',
    'hồ',
    'ghềnh'
  ],

  'Văn hóa': [
    'chùa',
    'bảo tàng',
    'nhà thờ',
    'thánh địa',
    'phố cổ',
    'làng'
  ]
};

// ================================
// CHUẨN HÓA ĐỊA ĐIỂM
// ================================

function mapPlace(place) {
  const rawCategory =
    place.rawCategory || place.category || '';

  const address = place.address || '';

  const parts = address
    .split(',')
    .map(x => x.trim())
    .filter(Boolean);

  const district =
    place.district ||
    (parts.length >= 2
      ? parts[parts.length - 2]
      : 'Đà Nẵng');

  return {
    ...place,

    category:
      CATEGORY_LABEL[rawCategory] ||
      place.category ||
      'Tham quan',

    rawCategory,

    district,

    area: place.area || district,

    emoji:
      place.emoji ||
      CATEGORY_EMOJI[rawCategory] ||
      '📍',

    description: place.description || '',

    activities: Array.isArray(place.activities)
      ? place.activities
      : [],

    latitude:
      place.latitude ?? place.lat ?? null,

    longitude:
      place.longitude ?? place.lng ?? null
  };
}

// ================================
// XỬ LÝ THÔNG BÁO LỖI
// ================================

function errorMessage(data, status) {
  if (Array.isArray(data?.detail)) {
    return data.detail
      .map(item =>
        item.msg ||
        item.message ||
        JSON.stringify(item)
      )
      .join('; ');
  }

  if (typeof data?.detail === 'string') {
    return data.detail;
  }

  if (Array.isArray(data?.details)) {
    return data.details
      .map(item =>
        item.message ||
        item.msg ||
        JSON.stringify(item)
      )
      .join('; ');
  }

  return (
    (typeof data?.error === 'string' ? data.error : data?.error?.message) ||
    data?.message ||
    `HTTP ${status}`
  );
}

// ================================
// KIỂM TRA JWT TOKEN
// ================================

function validLocalToken(token) {
  if (!token || token === 'demo-token') {
    return false;
  }

  try {
    const parts = token.split('.');

    if (parts.length !== 3) {
      return false;
    }

    const payload = JSON.parse(
      atob(
        parts[1]
          .replace(/-/g, '+')
          .replace(/_/g, '/')
      )
    );

    return (
      !payload.exp ||
      payload.exp * 1000 > Date.now()
    );

  } catch {
    return false;
  }
}

// Kiểm tra ở đây chỉ để cập nhật giao diện.
// Backend vẫn phải xác thực chữ ký và quyền của JWT.

function itineraryAccountKey() {
  const user = API.user();
  return user?.email || (user?.id ? `user:${user.id}` : 'guest');
}

function itineraryIdKey() {
  return 'lg_itinerary_server_id_' + itineraryAccountKey();
}

function savedItinerariesKey() {
  return 'lg_saved_itineraries_' + itineraryAccountKey();
}

// ================================
// API CHÍNH
// ================================

const API = {

  // ==============================
  // GỬI REQUEST ĐẾN BACKEND
  // ==============================

  async request(
    path,
    {
      method = 'GET',
      body,
      auth = false,
      headers: extraHeaders = {}
    } = {}
  ) {
    const token = localStorage.getItem(
      CFG.TOKEN_KEY
    );

    const headers = {
      Accept: 'application/json'
    };

    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }

    if (auth && validLocalToken(token)) {
      headers.Authorization = `Bearer ${token}`;
    }
    Object.assign(headers, extraHeaders);

    let response;

    try {

    response = await fetch(
  (CFG.API_BASE || '').replace(/\/$/, '') + path,
  {
    method,
    headers,
    credentials: "include",

    body: body === undefined
      ? undefined
      : JSON.stringify(body)
  }
);


    } catch {
      throw new Error(
        'Không kết nối được Backend. ' +
        'Kiểm tra FastAPI, CORS và API_BASE.'
      );
    }

    const data = await response
      .json()
      .catch(() => ({}));

    if (!response.ok) {

      if (response.status === 401 && auth) {
        this._cookieAuthenticated = false;
        localStorage.removeItem(CFG.TOKEN_KEY);
        localStorage.removeItem('lg_current_user');
      }

      const error = new Error(errorMessage(data, response.status));
      error.status = response.status;
      throw error;
    }

    return data;
  },

  // ==============================
  // ĐĂNG KÝ TÀI KHOẢN
  // ==============================

  async register(name, email, password) {

    if (!CFG.USE_MOCK) {
      return this.request('/auth/register', {
        method: 'POST',

        body: {
          username: name.trim(),
          email: email.trim(),
          password
        }
      });
    }

    await delay();

    const users = store.get('lg_users', []);

    const normalizedEmail =
      email.trim().toLowerCase();

    if (
      users.some(user =>
        user.email === normalizedEmail
      )
    ) {
      throw new Error(
        'Email đã tồn tại trong dữ liệu demo.'
      );
    }

    users.push({
      id: Date.now(),
      name,
      email: normalizedEmail,
      password
    });

    store.set('lg_users', users);

    return {
      message: 'Đăng ký thành công'
    };
  },

  // ==============================
  // ĐĂNG NHẬP EMAIL
  // ==============================

  async login(email, password) {

    if (!CFG.USE_MOCK) {

      const result = await this.request(
        '/auth/login',
        {
          method: 'POST',

          body: {
            email: email.trim(),
            password
          }
        }
      );

      if (!result.access_token) {
        throw new Error(
          'Backend không trả về JWT token.'
        );
      }

      const user = {
        id: result.user_id,

        name:
          result.username ||
          email.split('@')[0],

        email: result.email || email,

        role: result.role
      };

      localStorage.setItem(
        CFG.TOKEN_KEY,
        result.access_token
      );

      store.set('lg_current_user', user);

      return user;
    }

    // Đăng nhập demo
    await delay();

    const user = store.get(
      'lg_users',
      []
    ).find(item =>
      item.email === email.trim().toLowerCase() &&
      item.password === password
    );

    if (!user) {
      throw new Error(
        'Email hoặc mật khẩu không đúng.'
      );
    }

    const safe = {
      id: user.id,
      name: user.name,
      email: user.email
    };

    store.set('lg_current_user', safe);

    localStorage.setItem(
      CFG.TOKEN_KEY,
      'demo-token'
    );

    return safe;
  },

  // ==============================
  // ĐĂNG XUẤT
  // ==============================

  async logout() {
    if (!CFG.USE_MOCK) {
      await this.request('/auth/logout', { method: 'POST' });
    }
    this._cookieAuthenticated = false;
    localStorage.removeItem(
      CFG.TOKEN_KEY
    );

    localStorage.removeItem(
      'lg_current_user'
    );

    sessionStorage.removeItem(
      'danang_oauth_user'
    );

    location.href = 'login.html';
  },

  // ==============================
  // LẤY USER ĐANG ĐĂNG NHẬP
  // ==============================

  user() {
    return store.get(
      'lg_current_user'
    );
  },

  // ==============================
  // KIỂM TRA ĐĂNG NHẬP
  // ==============================


isLogged() {
  const token = localStorage.getItem(CFG.TOKEN_KEY);

  return CFG.USE_MOCK
    ? !!token
    : validLocalToken(token) ||
      this._cookieAuthenticated === true;
},

  // ==============================
  // LẤY THÔNG TIN TÀI KHOẢN
  // ==============================


async getProfile() {

  if (CFG.USE_MOCK) {
    return this.user();
  }

  let result;
  try {
    // Ưu tiên phiên cookie đã được backend xác nhận trên cả trang thường và trang callback.
    result = await this.request('/auth/me');
    if (!result?.id) throw new Error('Backend không xác nhận tài khoản đăng nhập.');
    this._cookieAuthenticated = true;
    localStorage.removeItem(CFG.TOKEN_KEY);
  } catch (error) {
    this._cookieAuthenticated = false;
    if (error.status !== 401 && error.status !== 403) throw error;

    // Các phiên email từ phiên bản cũ vẫn có thể xác thực bằng Bearer.
    if (!validLocalToken(localStorage.getItem(CFG.TOKEN_KEY))) {
      localStorage.removeItem(CFG.TOKEN_KEY);
      localStorage.removeItem('lg_current_user');
      return null;
    }
    try {
      result = await this.request('/auth/me', { auth: true });
      if (!result?.id) throw new Error('Backend không xác nhận tài khoản đăng nhập.');
    } catch (legacyError) {
      if (legacyError.status !== 401 && legacyError.status !== 403) throw legacyError;
      localStorage.removeItem(CFG.TOKEN_KEY);
      localStorage.removeItem('lg_current_user');
      return null;
    }
  }

  const user = {
    id: result.id,
    name: result.username || result.name || result.email,
    email: result.email,
    role: result.role
  };
  store.set('lg_current_user', user);
  return user;
},

  // ==============================
  // LẤY DANH SÁCH ĐỊA ĐIỂM
  // ==============================

  async places(params = {}) {

    if (!CFG.USE_MOCK) {

      const category = params.category;

      const query = new URLSearchParams();

      const keyword =
        params.q || params.keyword;

      if (keyword) {
        query.set('keyword', keyword);
      }

      if (
        category &&
        category !== 'all'
      ) {
        query.set(
          'category',
          CATEGORY_TO_DB[category] || category
        );
      }

      const limit = 100;
      let places = [];
      let skip = 0;
      let total = Infinity;

      do {
        query.set('limit', String(limit));
        query.set('skip', String(skip));

        const data = await this.request(
          '/places/?' + query.toString()
        );
        const page = normalizePlaces(data).map(mapPlace);
        places.push(...page);
        skip += page.length;
        total = Number(data.total);

        if (
          !params.allPages ||
          page.length < limit ||
          !Number.isFinite(total) ||
          skip >= total
        ) {
          break;
        }
      } while (skip < total);

      if (TOPIC_WORDS[category]) {

        const words = TOPIC_WORDS[category];

        places = places.filter(place => {
          const text = (
            `${place.name} ${place.description}`
          ).toLocaleLowerCase('vi');

          return words.some(word =>
            text.includes(word)
          );

        }).map(place => ({
          ...place,
          category
        }));
      }

      return places;
    }

    // Dữ liệu demo
    await delay();

    const q = (
      params.q ||
      params.keyword ||
      ''
    ).toLocaleLowerCase('vi');

    return (
      window.DEMO_PLACES || []
    ).filter(place => {

      const searchable = [
        place.name,
        place.description,
        place.district,
        place.area,
        ...(place.activities || [])
      ]
        .join(' ')
        .toLocaleLowerCase('vi');

      return (
        (!q || searchable.includes(q)) &&
        (
          !params.category ||
          params.category === 'all' ||
          place.category === params.category
        )
      );
    });
  },

  // ==============================
  // LẤY CHI TIẾT MỘT ĐỊA ĐIỂM
  // ==============================

  async place(id) {

    if (!CFG.USE_MOCK) {

      const data = await this.request(
        '/places/' + encodeURIComponent(id)
      );

      return mapPlace(data);
    }

    await delay();

    return (
      window.DEMO_PLACES || []
    ).find(place =>
      String(place.id) === String(id)
    ) || null;
  },

  async nearby(latitude, longitude, radiusKm = 5, category = '') {
    const latitudeValue = Number(latitude);
    const longitudeValue = Number(longitude);
    const radiusValue = Number(radiusKm);

    if (
      !Number.isFinite(latitudeValue) ||
      latitudeValue < -90 ||
      latitudeValue > 90 ||
      !Number.isFinite(longitudeValue) ||
      longitudeValue < -180 ||
      longitudeValue > 180
    ) {
      throw new Error('Vui lòng cung cấp vị trí hợp lệ để tìm địa điểm gần đây.');
    }
    if (!Number.isFinite(radiusValue) || radiusValue <= 0 || radiusValue > 50) {
      throw new Error('Bán kính tìm kiếm phải lớn hơn 0 và không quá 50 km.');
    }

    if (!CFG.USE_MOCK) {
      const query = new URLSearchParams({
        latitude: String(latitudeValue),
        longitude: String(longitudeValue),
        radius_km: String(radiusValue)
      });

      if (category && category !== 'all') {
        query.set('category', CATEGORY_TO_DB[category] || category);
      }

      const data = await this.request(
        '/places/nearby?' + query.toString()
      );

      return normalizePlaces(data).map(mapPlace);
    }

    const radians = degrees => (degrees * Math.PI) / 180;
    const places = await this.places({ category });

    return places
      .filter(place =>
        Number.isFinite(Number(place.latitude)) &&
        Number.isFinite(Number(place.longitude))
      )
      .map(place => {
        const latitudeDelta = radians(Number(place.latitude) - latitudeValue);
        const longitudeDelta = radians(Number(place.longitude) - longitudeValue);
        const value =
          Math.sin(latitudeDelta / 2) ** 2 +
          Math.cos(radians(latitudeValue)) *
            Math.cos(radians(Number(place.latitude))) *
            Math.sin(longitudeDelta / 2) ** 2;
        const distance = 6371 * 2 * Math.atan2(
          Math.sqrt(value),
          Math.sqrt(1 - Math.min(1, value))
        );

        return { ...place, distance_km: Number(distance.toFixed(2)) };
      })
      .filter(place => place.distance_km <= radiusValue)
      .sort((a, b) => a.distance_km - b.distance_km);
  },

  // ==============================
  // GỢI Ý ĐỊA ĐIỂM
  // ==============================

  async recommend(category = 'all') {

    if (!CFG.USE_MOCK) {

      const query = new URLSearchParams({
        limit: '20'
      });

      if (
        category &&
        category !== 'all'
      ) {
        query.set('category', category);
      }

      const data = await this.request(
        '/recommendations?' +
        query.toString()
      );

      return normalizePlaces(data)
        .map(mapPlace)
        .map(place =>
          TOPIC_WORDS[category]
            ? { ...place, category }
            : place
        );
    }

    const places = await this.places({
      category
    });

    return places.slice(0, 4);
  },

  // ==============================
  // CHAT AI
  // ==============================

  async listChatHistory() {
    return this.request('/api/ai-guide/history', {
      auth: true
    });
  },

  async getChatHistory(sessionId) {
    return this.request(
      `/api/ai-guide/history/${encodeURIComponent(sessionId)}`,
      { auth: true }
    );
  },

  async chat(message) {

    if (!CFG.USE_MOCK) {

      const result = await this.request(
        '/agent/chat',
        {
          method: 'POST',

          body: {
            message: String(message).trim()
          }
        }
      );

      return (
        result.reply ||
        result.answer ||
        result.response ||
        'AI chưa trả về nội dung.'
      );
    }

    await delay();

    const places = (
      window.DEMO_PLACES || []
    ).slice(0, 3);

    return (
      '🤖 Chế độ demo — chưa gọi AI thật.\n\n' +
      'Gợi ý: ' +
      places.map(p => p.name).join(', ') +
      '.'
    );
  },

  // ==============================
  // DANH SÁCH YÊU THÍCH
  // ==============================

  async favorites() {

    if (!CFG.USE_MOCK) {

      const ids = await this.request(
        '/favorites',
        {
          auth: true
        }
      );

      return Array.isArray(ids)
        ? ids
        : [];
    }

    return store.get(
      'lg_favorites_' +
      (this.user()?.email || 'guest'),
      []
    );
  },

  // ==============================
  // THÊM / XÓA YÊU THÍCH
  // ==============================

  async toggleFavorite(id) {

    if (!CFG.USE_MOCK) {

      const result = await this.request(
        '/favorites/' +
        encodeURIComponent(id),
        {
          method: 'POST',
          auth: true
        }
      );

      return Array.isArray(
        result.place_ids
      )
        ? result.place_ids
        : [];
    }

    const key =
      'lg_favorites_' +
      (this.user()?.email || 'guest');

    let ids = store.get(key, []);

    const numericId = Number(id);

    ids = ids.includes(numericId)
      ? ids.filter(x => x !== numericId)
      : [...ids, numericId];

    store.set(key, ids);

    return ids;
  },

  // ==============================
  // LẤY LỊCH TRÌNH
  // ==============================

  async itinerarySummaries() {
    if (CFG.USE_MOCK) {
      return store.get(savedItinerariesKey(), []);
    }
    const result = await this.request('/itineraries/?limit=50', { auth: true });
    return result.itineraries || [];
  },

  async savedItineraries() {
    const records = await this.itinerarySummaries();
    if (CFG.USE_MOCK) return records;
    return Promise.all(records.map(itinerary => this.itineraryDetail(itinerary.id)));
  },

  async itineraryDetail(id) {
    if (CFG.USE_MOCK) {
      return store.get(savedItinerariesKey(), []).find(trip => String(trip.id) === String(id));
    }
    return this.request('/itineraries/' + encodeURIComponent(id), { auth: true });
  },

  async saveChatItinerary(itinerary) {
    if (CFG.USE_MOCK) {
      const key = savedItinerariesKey();
      const saved = store.get(key, []);
      const record = {
        id: Date.now(),
        title: itinerary.title,
        description: itinerary.description,
        total_days: itinerary.duration_days,
        itinerary_data: itinerary,
        items: []
      };
      store.set(key, [record, ...saved]);
      return record;
    }

    return this.request('/itineraries/from-chat', {
      method: 'POST',
      auth: true,
      body: { itinerary }
    });
  },

  async deleteSavedItinerary(id) {
    if (CFG.USE_MOCK) {
      const key = savedItinerariesKey();
      const saved = store.get(key, []);
      store.set(key, saved.filter(item => String(item.id) !== String(id)));
      return { status: 'success' };
    }

    return this.request('/itineraries/' + id, {
      method: 'DELETE',
      auth: true
    });
  },

  async itinerary(preferredId) {
    const records = await this.itinerarySummaries();
    const selected = records.find(trip => String(trip.id) === String(preferredId))
      || records.find(trip => String(trip.id) === String(store.get(itineraryIdKey())))
      || records.find(trip => trip.description === 'manual_places_v1' || trip.title === 'Lịch trình Đà Nẵng')
      || records[0];
    if (!selected) return [];

    const detail = await this.itineraryDetail(selected.id);
    const itemIds = (detail.items || []).map(item => item.place_id);
    const snapshotIds = (detail.itinerary_data?.days || []).flatMap(
      day => (day.items || []).map(item => item.place_id)
    );
    return [...new Set([...itemIds, ...snapshotIds].filter(id => id != null))];
  },

  async createItineraryWithPlace({ title, startDate, endDate, totalDays, place, day }) {
    const item = { place_id: place.id, day_number: day, order_index: 1 };
    let created;
    if (CFG.USE_MOCK) {
      const id = Date.now();
      created = {
        id,
        title,
        start_date: startDate,
        end_date: endDate,
        total_days: totalDays,
        items: [{ ...item, id, itinerary_id: id, place }]
      };
      const records = store.get(savedItinerariesKey(), []);
      store.set(savedItinerariesKey(), [created, ...records]);
    } else {
      created = await this.request('/itineraries/', {
        method: 'POST',
        auth: true,
        body: {
          title,
          start_date: startDate,
          end_date: endDate,
          total_days: totalDays,
          items: [item]
        }
      });
    }
    store.set(itineraryIdKey(), created.id);
    return created;
  },

  async addPlaceToItinerary(itineraryId, place, day) {
    let added;
    if (CFG.USE_MOCK) {
      const records = store.get(savedItinerariesKey(), []);
      const itinerary = records.find(item => String(item.id) === String(itineraryId));
      if (!itinerary) throw new Error('Không tìm thấy lịch trình.');
      if (day < 1 || day > itinerary.total_days) throw new Error('Ngày đã chọn không có trong lịch trình.');

      const items = itinerary.items ||= [];
      const snapshot = itinerary.itinerary_data?.days?.find(entry => entry.day_number === day);
      const dayItems = items.filter(item => item.day_number === day);
      const snapshotItems = snapshot?.items || [];
      if ([...dayItems, ...snapshotItems].some(item => Number(item.place_id) === place.id)) {
        throw new Error('Địa điểm đã có trong ngày này.');
      }
      const order = Math.max(
        0,
        ...dayItems.map(item => Number(item.order_index) || 0),
        ...snapshotItems.map(item => Number(item.order) || 0)
      ) + 1;
      const latestId = Math.max(0, ...items.map(item => Number(item.id) || 0));
      added = {
        id: Math.max(Date.now(), latestId + 1),
        itinerary_id: itineraryId,
        place_id: place.id,
        day_number: day,
        order_index: order,
        place
      };
      items.push(added);
      if (snapshot) {
        (snapshot.items ||= []).push({ order, kind: 'visit', place_id: place.id, title: place.name });
      }
      store.set(savedItinerariesKey(), records);
    } else {
      added = await this.request('/itineraries/' + encodeURIComponent(itineraryId) + '/items', {
        method: 'POST',
        auth: true,
        body: { place_id: place.id, day_number: day }
      });
    }
    store.set(itineraryIdKey(), itineraryId);
    return added;
  },

  async deleteItineraryItem(itineraryId, itemId) {
    if (CFG.USE_MOCK) {
      const records = store.get(savedItinerariesKey(), []);
      const itinerary = records.find(item => String(item.id) === String(itineraryId));
      const index = itinerary?.items?.findIndex(item => String(item.id) === String(itemId)) ?? -1;
      if (index < 0) throw new Error('Không tìm thấy điểm dừng.');
      const [removed] = itinerary.items.splice(index, 1);
      const day = itinerary.itinerary_data?.days?.find(entry => entry.day_number === removed.day_number);
      const snapshotIndex = day?.items?.findIndex(item => (
        item.order === removed.order_index && item.place_id === removed.place_id
      )) ?? -1;
      if (snapshotIndex >= 0) day.items.splice(snapshotIndex, 1);
      store.set(savedItinerariesKey(), records);
      return { status: 'success' };
    }
    return this.request(
      '/itineraries/' + encodeURIComponent(itineraryId) + '/items/' + encodeURIComponent(itemId),
      { method: 'DELETE', auth: true }
    );
  },

  async deleteItineraryActivity(itineraryId, dayNumber, activity) {
    if (CFG.USE_MOCK) {
      const records = store.get(savedItinerariesKey(), []);
      const itinerary = records.find(item => String(item.id) === String(itineraryId));
      const day = itinerary?.itinerary_data?.days?.find(entry => entry.day_number === dayNumber);
      const index = day?.items?.findIndex(item => JSON.stringify(item) === JSON.stringify(activity)) ?? -1;
      if (index < 0) throw new Error('Không tìm thấy hoạt động.');
      day.items.splice(index, 1);
      store.set(savedItinerariesKey(), records);
      return { status: 'success' };
    }
    return this.request(
      '/itineraries/' + encodeURIComponent(itineraryId) + '/days/' + encodeURIComponent(dayNumber)
        + '/activities/' + encodeURIComponent(activity.order),
      { method: 'DELETE', auth: true, body: activity }
    );
  }
};

// ================================
// CHO CÁC FILE JS KHÁC SỬ DỤNG
// ================================

window.API = API;
