const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'js', 'api.js'), 'utf8');

function itineraryApi(mode = false) {
  const localData = new Map([
    ['lg_current_user', JSON.stringify({ id: 23 })],
  ]);
  const window = {
    location: { origin: 'https://guide.example.test' },
    LOCAL_GUIDE_CONFIG: { API_BASE: 'https://guide.example.test', USE_MOCK: mode },
  };
  const context = vm.createContext({
    window,
    localStorage: {
      getItem: key => localData.get(key) ?? null,
      setItem: (key, value) => localData.set(key, String(value)),
      removeItem: key => localData.delete(key),
    },
  });
  vm.runInContext(script, context, { filename: 'api.js' });
  return { api: window.API, localData };
}

test('adding a place appends only the selected stop to the chosen day', async () => {
  const { api, localData } = itineraryApi();
  api.request = async (url, options) => {
    assert.equal(url, '/itineraries/42/items');
    assert.deepEqual(JSON.parse(JSON.stringify(options)), {
      method: 'POST', auth: true, body: { place_id: 17, day_number: 3 },
    });
    return { id: 8 };
  };

  const stop = await api.addPlaceToItinerary(42, { id: 17, name: 'Sơn Trà' }, 3);
  assert.equal(stop.id, 8);
  assert.equal(localData.get('lg_itinerary_server_id_user:23'), '42');
});

test('creating an itinerary saves its dates and the first stop in one request', async () => {
  const { api } = itineraryApi();
  api.request = async (url, options) => {
    assert.equal(url, '/itineraries/');
    assert.deepEqual(JSON.parse(JSON.stringify(options)), {
      method: 'POST',
      auth: true,
      body: {
        title: 'Cuối tuần ở Đà Nẵng',
        start_date: '2026-12-30',
        end_date: '2027-01-01',
        total_days: 3,
        items: [{ place_id: 17, day_number: 2, order_index: 1 }],
      },
    });
    return { id: 42 };
  };

  const trip = await api.createItineraryWithPlace({
    title: 'Cuối tuần ở Đà Nẵng',
    startDate: '2026-12-30',
    endDate: '2027-01-01',
    totalDays: 3,
    place: { id: 17, name: 'Sơn Trà' },
    day: 2,
  });
  assert.equal(trip.id, 42);
});

test('a duplicate on the same day leaves other days unchanged', async () => {
  const { api } = itineraryApi(true);
  const place = { id: 17, name: 'Sơn Trà' };
  const trip = await api.createItineraryWithPlace({ title: 'Weekend', totalDays: 3, place, day: 2 });
  await assert.rejects(api.addPlaceToItinerary(trip.id, place, 2), /Địa điểm đã có/);
  const nextStop = await api.addPlaceToItinerary(trip.id, place, 3);
  await api.deleteItineraryItem(trip.id, nextStop.id);

  const saved = await api.itineraryDetail(trip.id);
  assert.equal(saved.items.length, 1);
  assert.equal(saved.items[0].day_number, 2);
});
