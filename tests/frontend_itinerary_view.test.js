const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'js', 'itinerary.js'), 'utf8');

function fixture() {
  const firstStop = { order: 1, place_id: 7, title: 'Mỹ Khê buổi sáng', address: 'Sơn Trà' };
  const customStop = { order: 2, place_id: null, title: 'Nghỉ tại khách sạn' };
  const secondStop = { order: 1, place_id: 7, title: 'Mỹ Khê lúc hoàng hôn' };
  return {
    trip: {
      id: 12,
      title: 'Cuối tuần ở Đà Nẵng',
      total_days: 2,
      start_date: '2026-12-12',
      itinerary_data: { days: [
        { day_number: 1, items: [firstStop, customStop] },
        { day_number: 2, items: [secondStop] }
      ] },
      items: [
        { id: 31, day_number: 1, order_index: 1, place_id: 7 },
        { id: 42, day_number: 2, order_index: 1, place_id: 7 },
        { id: 43, day_number: 2, order_index: 2, place_id: 8, place: { name: 'Cầu Rồng' } }
      ]
    },
    customStop
  };
}

async function page(trip, apiOverrides = {}) {
  const state = { trips: [trip], dialogResult: 'confirm' };
  const messages = [];
  const events = {};
  const host = {
    innerHTML: '',
    addEventListener(name, listener) { events[name] = listener; },
    setAttribute() {},
    querySelectorAll() { return []; }
  };
  const summary = {
    '#itinerary-count': {},
    '#summary-days': {},
    '#summary-stops': {}
  };
  const elements = {
    ...summary,
    '#itinerary-list': host,
    '#itinerary-delete-title': {},
    '#itinerary-delete-description': {},
    '#itinerary-confirm-delete': {},
    '#itinerary-delete-dialog': {
      addEventListener(name, listener) { events[name] = listener; },
      showModal() {
        this.returnValue = state.dialogResult;
        events.close();
      }
    }
  };

  vm.runInNewContext(script, {
    document: { addEventListener(name, listener) { events[name] = listener; } },
    window: { location: { search: '' } },
    URLSearchParams,
    $: selector => elements[selector],
    protect: async () => true,
    esc: value => String(value ?? '').replace(/&/g, '&amp;'),
    flash: (message, type) => messages.push({ message, type }),
    API: {
      savedItineraries: async () => state.trips,
      ...apiOverrides
    }
  });
  await events.DOMContentLoaded();

  function attributeAt(name, index) {
    const values = [...host.innerHTML.matchAll(new RegExp(name + '="([^"]+)"', 'g'))];
    assert.ok(values[index], 'Missing action ' + name);
    return values[index][1];
  }

  const click = (key, value) => events.click({
    target: { closest: () => ({ dataset: { [key]: value }, hasAttribute: () => false }) }
  });

  return {
    host,
    state,
    summary,
    messages,
    removeStop: index => click('deleteStop', attributeAt('data-delete-stop', index)),
    removeTrip: () => click('deleteItinerary', attributeAt('data-delete-itinerary', 0))
  };
}

test('groups AI, manual and snapshot-only stops by day without rendering paired rows twice', async () => {
  const { trip } = fixture();
  const view = await page(trip);
  assert.equal(view.summary['#itinerary-count'].textContent, '1');
  assert.equal(view.summary['#summary-days'].textContent, '2');
  assert.equal(view.summary['#summary-stops'].textContent, '4');
  assert.equal([...view.host.innerHTML.matchAll(/data-delete-stop=/g)].length, 4);
  assert.match(view.host.innerHTML, /Mỹ Khê buổi sáng/);
  assert.match(view.host.innerHTML, /Mỹ Khê lúc hoàng hôn/);
  assert.match(view.host.innerHTML, /Nghỉ tại khách sạn/);
  assert.match(view.host.innerHTML, /Cầu Rồng/);
  assert.ok(view.host.innerHTML.includes('places.html?itinerary=12&amp;day=2'));
  assert.ok(view.host.innerHTML.includes('www.google.com/maps/search'));
});

test('cancels and then removes only the database row paired with the selected day', async () => {
  const { trip } = fixture();
  const calls = [];
  const view = await page(trip, {
    deleteItineraryItem: async (tripId, rowId) => {
      calls.push([tripId, rowId]);
      trip.items = trip.items.filter(item => item.id !== rowId);
      trip.itinerary_data.days[0].items.shift();
    }
  });
  view.state.dialogResult = 'cancel';
  await view.removeStop(0);
  assert.deepEqual(calls, []);
  view.state.dialogResult = 'confirm';
  await view.removeStop(0);
  assert.deepEqual(calls, [[12, 31]]);
  assert.equal(view.summary['#summary-stops'].textContent, '3');
  assert.doesNotMatch(view.host.innerHTML, /Mỹ Khê buổi sáng/);
  assert.match(view.host.innerHTML, /Mỹ Khê lúc hoàng hôn/);
});

test('passes the original snapshot for a legacy activity and preserves the view if deletion fails', async () => {
  const { trip, customStop } = fixture();
  const calls = [];
  const view = await page(trip, {
    deleteItineraryActivity: async (tripId, day, activity) => {
      calls.push([tripId, day, activity]);
      throw new Error('Lịch trình đã thay đổi.');
    }
  });
  const before = view.host.innerHTML;
  await view.removeStop(1);
  assert.deepEqual(calls, [[12, 1, customStop]]);
  assert.equal(view.host.innerHTML, before);
  assert.equal(view.messages.at(-1).message, 'Lịch trình đã thay đổi.');
});

test('keeps deleting a whole itinerary separate from deleting one stop', async () => {
  const { trip } = fixture();
  const calls = [];
  const view = await page(trip, {
    deleteSavedItinerary: async tripId => { calls.push(tripId); view.state.trips = []; }
  });
  await view.removeTrip();
  assert.deepEqual(calls, [12]);
  assert.equal(view.summary['#itinerary-count'].textContent, '0');
  assert.match(view.host.innerHTML, /Chưa có lịch trình/);
});
