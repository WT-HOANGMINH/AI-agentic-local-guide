document.addEventListener('DOMContentLoaded', async () => {
  if (!(await protect())) return;

  const host = $('#itinerary-list');
  if (!host) return;

  const counts = {
    trips: $('#itinerary-count'),
    days: $('#summary-days'),
    stops: $('#summary-stops')
  };
  const dialog = $('#itinerary-delete-dialog');
  const dialogTitle = $('#itinerary-delete-title');
  const dialogDescription = $('#itinerary-delete-description');
  const dialogConfirm = $('#itinerary-confirm-delete');
  const actionTargets = new Map();
  const requestedId = new URLSearchParams(window.location.search).get('id');
  const dateFormat = new Intl.DateTimeFormat('vi-VN', { timeZone: 'UTC' });
  const dayDateFormat = new Intl.DateTimeFormat('vi-VN', {
    day: 'numeric', month: 'numeric', timeZone: 'UTC'
  });
  const numberFormat = new Intl.NumberFormat('vi-VN');
  let busy = false;

  const positiveInt = value => Number.isSafeInteger(Number(value)) && Number(value) > 0
    ? Number(value)
    : null;

  function dateFromString(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const date = new Date(value + 'T00:00:00Z');
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
      ? date
      : null;
  }

  function groupDays(itinerary) {
    const plan = itinerary.itinerary_data;
    const rows = Array.isArray(itinerary.items) ? itinerary.items : [];
    const snapshots = Array.isArray(plan?.days) ? plan.days : [];
    const totalDays = positiveInt(itinerary.total_days) || positiveInt(plan?.duration_days) || 1;
    const grouped = new Map(Array.from(
      { length: Math.min(totalDays, 30) },
      (_, index) => [index + 1, []]
    ));
    const group = number => {
      if (!grouped.has(number)) grouped.set(number, []);
      return grouped.get(number);
    };
    const matched = new Set();

    for (const day of snapshots) {
      const dayNumber = positiveInt(day.day_number);
      if (!dayNumber || !Array.isArray(day.items)) continue;
      const entries = group(dayNumber);
      for (const activity of day.items) {
        const order = positiveInt(activity.order);
        const matches = rows.filter(row =>
          !matched.has(row.id)
          && order !== null
          && positiveInt(row.day_number) === dayNumber
          && positiveInt(row.order_index) === order
          && positiveInt(row.place_id) === positiveInt(activity.place_id)
        );
        const row = matches.length === 1 ? matches[0] : null;
        if (row) matched.add(row.id);
        entries.push({ activity, row, order });
      }
    }

    for (const row of rows) {
      if (!matched.has(row.id)) {
        group(positiveInt(row.day_number) || 1).push({
          row,
          order: positiveInt(row.order_index)
        });
      }
    }

    return [...grouped.entries()].sort(([a], [b]) => a - b).map(([number, entries]) => ({
      number,
      stops: entries.sort((a, b) => (a.order ?? Infinity) - (b.order ?? Infinity))
    }));
  }

  function addAction(action, attribute) {
    const id = String(actionTargets.size);
    actionTargets.set(id, action);
    return `${attribute}="${id}"`;
  }

  function renderStop(stop, tripId, dayNumber) {
    const { activity, row, order } = stop;
    const title = activity?.title || row?.place?.name || row?.notes || 'Hoạt động';
    const address = activity?.address || row?.place?.address || '';
    const time = [activity?.start_time, activity?.end_time].filter(Boolean).join(' – ')
      || row?.time_slot;
    const notes = activity?.description || row?.notes;
    const cost = Number(activity?.estimated_cost_vnd ?? row?.estimated_cost);
    const placeQuery = encodeURIComponent(address ? `${title}, ${address}` : title);
    const canDelete = positiveInt(row?.id) || (activity && order);
    const deleteAttributes = canDelete
      ? addAction({ rowId: row?.id, activity, tripId, dayNumber, title }, 'data-delete-stop')
      : '';

    return `
      <li class="itinerary-stop">
        <div class="itinerary-stop-content">
          <h4>${esc(title)}</h4>
          ${address ? `<p>${esc(address)}</p>` : ''}
          ${notes && notes !== title && notes !== address ? `<p class="itinerary-stop-note">${esc(notes)}</p>` : ''}
          ${time || cost > 0 ? `
            <div class="itinerary-stop-meta">
              ${time ? `<span>${esc(time)}</span>` : ''}
              ${cost > 0 ? `<span>Dự kiến ${numberFormat.format(cost)} ₫</span>` : ''}
            </div>
          ` : ''}
        </div>
        <div class="itinerary-stop-actions">
          <a class="itinerary-map-link" href="https://www.google.com/maps/search/?api=1&query=${esc(placeQuery)}"
             target="_blank" rel="noopener noreferrer" aria-label="Mở bản đồ ${esc(title)}">
            Bản đồ <span aria-hidden="true">↗</span>
          </a>
          ${canDelete ? `
            <button type="button" class="itinerary-remove-stop" ${deleteAttributes}
                    aria-label="Xóa điểm dừng ${esc(title)}">Xóa điểm dừng</button>
          ` : ''}
        </div>
      </li>
    `;
  }

  function renderTrip(itinerary, days) {
    const plan = itinerary.itinerary_data;
    const title = itinerary.title || plan?.title || 'Lịch trình';
    const description = itinerary.description === 'manual_places_v1'
      ? '' : itinerary.description || plan?.description;
    const startDate = dateFromString(itinerary.start_date || plan?.travel_date);
    const stopCount = days.reduce((sum, day) => sum + day.stops.length, 0);
    const deleteAttributes = addAction(
      { tripId: itinerary.id, title, wholeTrip: true }, 'data-delete-itinerary'
    );

    return `
      <article class="itinerary-trip" data-itinerary-id="${esc(itinerary.id)}" tabindex="-1">
        <header class="itinerary-trip-header">
          <div>
            <h2>${esc(title)}</h2>
            <p class="itinerary-trip-meta">
              ${days.length} ngày · ${stopCount} điểm dừng${startDate ? ` · ${dateFormat.format(startDate)}` : ''}
            </p>
          </div>
          <button type="button" class="itinerary-remove-trip" ${deleteAttributes}>Xóa lịch trình</button>
        </header>
        ${description ? `<p class="itinerary-trip-description">${esc(description)}</p>` : ''}
        <div class="itinerary-days">
          ${days.map(day => {
            const date = startDate ? new Date(startDate) : null;
            if (date) date.setUTCDate(date.getUTCDate() + day.number - 1);
            const addLink = 'places.html?' + new URLSearchParams({
              itinerary: String(itinerary.id),
              day: String(day.number)
            });
            return `
              <section class="itinerary-day">
                <header class="itinerary-day-header">
                  <h3><span class="itinerary-day-label">Ngày ${day.number}</span>
                    ${date ? `<span class="itinerary-day-date">${dayDateFormat.format(date)}</span>` : ''}
                  </h3>
                  <a class="itinerary-add-stop" href="${esc(addLink)}">+ Thêm địa điểm</a>
                </header>
                ${day.stops.length
                  ? `<ol class="itinerary-stops">${day.stops.map(stop =>
                    renderStop(stop, itinerary.id, day.number)
                  ).join('')}</ol>`
                  : '<p class="itinerary-empty-day">Chưa có điểm dừng.</p>'}
              </section>
            `;
          }).join('')}
        </div>
      </article>
    `;
  }

  async function load({ focusId, refresh = false } = {}) {
    host.setAttribute('aria-busy', 'true');
    try {
      const itineraries = await API.savedItineraries();
      const views = itineraries.map(itinerary => ({ itinerary, days: groupDays(itinerary) }));
      counts.trips.textContent = numberFormat.format(views.length);
      counts.days.textContent = numberFormat.format(views.reduce((sum, view) => sum + view.days.length, 0));
      counts.stops.textContent = numberFormat.format(views.reduce(
        (sum, view) => sum + view.days.reduce((subtotal, day) => subtotal + day.stops.length, 0),
        0
      ));
      actionTargets.clear();
      host.innerHTML = views.length
        ? views.map(({ itinerary, days }) => renderTrip(itinerary, days)).join('')
        : `
          <div class="itinerary-notice">
            <h2>Chưa có lịch trình</h2>
            <p>Thêm địa điểm từ danh sách hoặc lưu lịch trình do Chat AI gợi ý.</p>
            <a href="chat.html" class="btn btn-outline-primary">Mở Chat AI</a>
          </div>
        `;
      if (focusId) {
        const selected = [...host.querySelectorAll('[data-itinerary-id]')]
          .find(item => item.dataset.itineraryId === String(focusId));
        selected?.focus({ preventScroll: refresh });
      }
      return true;
    } catch (error) {
      for (const count of Object.values(counts)) count.textContent = '—';
      host.innerHTML = `
        <div class="itinerary-notice">
          <p>Không thể tải lịch trình.</p>
          <button type="button" data-retry-itineraries class="btn btn-outline-primary">Thử lại</button>
        </div>
      `;
      if (!refresh) flash(error.message || 'Không thể tải lịch trình.');
      return false;
    } finally {
      host.setAttribute('aria-busy', 'false');
    }
  }

  function confirmDelete({ title, wholeTrip }) {
    dialogTitle.textContent = wholeTrip ? 'Xóa cả lịch trình?' : 'Xóa điểm dừng?';
    dialogDescription.textContent = wholeTrip
      ? `Bạn sẽ xóa “${title}” và tất cả điểm dừng trong lịch trình này.`
      : `Xóa “${title}” khỏi lịch trình?`;
    dialogConfirm.textContent = wholeTrip ? 'Xóa lịch trình' : 'Xóa điểm dừng';
    dialog.returnValue = '';
    return new Promise(resolve => {
      dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true });
      dialog.showModal();
    });
  }

  host.addEventListener('click', async event => {
    if (busy) return;

    const button = event.target.closest('[data-delete-stop], [data-delete-itinerary], [data-retry-itineraries]');
    if (!button || button.disabled) return;

    const retry = button.hasAttribute('data-retry-itineraries');
    const selectedAction = actionTargets.get(button.dataset.deleteStop ?? button.dataset.deleteItinerary);
    if (!retry && !selectedAction) return;

    busy = true;
    try {
      if (retry) {
        button.disabled = true;
        await load({ focusId: requestedId });
        return;
      }
      if (!(await confirmDelete(selectedAction))) return;

      button.disabled = true;
      const { tripId, rowId, dayNumber, activity, wholeTrip } = selectedAction;
      if (wholeTrip) {
        await API.deleteSavedItinerary(tripId);
      } else if (positiveInt(rowId)) {
        await API.deleteItineraryItem(tripId, rowId);
      } else {
        await API.deleteItineraryActivity(tripId, dayNumber, activity);
      }
      const refreshed = await load({ focusId: wholeTrip ? null : tripId, refresh: true });
      if (refreshed) {
        flash(wholeTrip ? 'Đã xóa lịch trình.' : 'Đã xóa điểm dừng.', 'success');
      } else {
        flash('Đã xóa. Hãy thử tải lại danh sách lịch trình.', 'warning');
      }
    } catch (error) {
      flash(error.message || 'Không thể xóa. Vui lòng thử lại.');
    } finally {
      button.disabled = false;
      busy = false;
    }
  });

  await load({ focusId: requestedId });
});