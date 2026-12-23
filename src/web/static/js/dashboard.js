// Minimal client glue for the linux-dual-wan-failover dashboard.
// HTMX handles all reactive UI; this file only renders JSON responses
// (config, history) and manages the diagnostics SSE stream.

(function () {
  // === helpers ============================================================

  // CSRF cookie is HttpOnly — read the token from the <meta> tag rendered
  // by base.html.j2 instead of from document.cookie.
  function getCsrfCookie() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') || '' : '';
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // SQLite stores ISO datetimes as "YYYY-MM-DD HH:MM:SS[.uuuuuu]".
  // JavaScript Date wants "YYYY-MM-DDTHH:MM:SS.SSS" (3-digit ms).
  function parseSqliteTs(ts) {
    if (!ts) return null;
    if (ts instanceof Date) return ts;
    if (typeof ts === 'number') return new Date(ts * 1000);
    const m = String(ts).match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d{1,6})?(Z|[+-]\d{2}:?\d{2})?$/);
    if (!m) return null;
    const ms = m[3] ? m[3].slice(0, 4) : ''; // .xxx (truncate microseconds)
    const tz = m[4] || '';
    const d = new Date(`${m[1]}T${m[2]}${ms}${tz}`);
    return isNaN(d.getTime()) ? null : d;
  }

  function fmtTs(ts) {
    if (ts == null || ts === '') return '';
    if (typeof ts === 'number' || /^\d+$/.test(ts)) {
      const d = new Date(Number(ts) * 1000);
      return isNaN(d.getTime()) ? String(ts) : d.toLocaleString('ru-RU');
    }
    const d = parseSqliteTs(ts);
    return d ? d.toLocaleString('ru-RU') : String(ts);
  }

  // Strip ANSI color escape codes from subprocess output.
  function stripAnsi(s) {
    // eslint-disable-next-line no-control-regex
    return String(s).replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '');
  }

  const EVENT_TYPE_CLASS = {
    failover: 'badge-failover',
    failback: 'badge-failback',
    test:     'badge-test',
  };
  function eventBadge(type) {
    const t = String(type || 'other');
    const cls = EVENT_TYPE_CLASS[t] || 'badge-other';
    return `<span class="badge ${cls}">${escapeHtml(({failover: "На резервный", failback: "На основной", test: "Проверка", other: "Прочее"})[t] || t)}</span>`;
  }


  const CONFIG_HELP_RU = {
  "FAILOVER_THRESHOLD_DOWN": "Порог оценки основного канала для переключения на резерв",
  "FAILURE_THRESHOLD": "Число неудачных проверок подряд для переключения",
  "RECOVERY_THRESHOLD": "Число успешных проверок подряд для возврата",
  "EMERGENCY_THRESHOLD": "Порог оценки для экстренного переключения без ожидания серии проверок",
  "ANTI_FLAPPING_DELAY": "Минимальный интервал между переключениями, сек",
  "MIN_FAILBACK_SCORE": "Минимальная оценка основного канала для возврата после стабилизации",
  "MIN_BACKUP_TIME": "Минимальное время на резервном канале до возврата, сек",
  "MIN_STABLE_DURATION": "Минимальное время непрерывной стабильности основного канала, сек",
  "STABILITY_RESET_THRESHOLD": "Порог оценки для записи сброса периода стабильности (не влияет на время возврата)",
  "LATENCY_CRITICAL": "Критическая задержка, мс",
  "LATENCY_WARNING": "Предупредительный порог задержки, мс",
  "PACKET_LOSS_CRITICAL": "Критическая потеря пакетов, %",
  "PACKET_LOSS_WARNING": "Предупредительный порог потери пакетов, %",
  "EMERGENCY_FAILBACK_DNS_THRESHOLD_MS": "Порог времени DNS на резервном канале для экстренного возврата, мс",
  "EMERGENCY_FAILBACK_MIN_BACKUP_TIME": "Минимальное время на резерве до экстренного возврата, сек"
};
  const REASON_RU = {score_based: 'По оценке качества', manual_failback: 'Ручной возврат на основной', manual_failover_force: 'Принудительное переключение на резерв', manual_select_primary: 'Ручной выбор основного', manual_select_backup: 'Ручной выбор резервного', instant_event: 'Событие сети', kernel_route_changed: 'Изменение системного маршрута', quota_block_failback: 'Лимит резервного канала', primary_no_carrier: 'Нет сигнала основного интерфейса', critical_packet_loss: 'Критическая потеря пакетов', emergency: 'Экстренное переключение', severely_degraded: 'Сильное ухудшение качества', failback: 'Восстановление основного канала'};
  function formatResult(status, body) {
    let data;
    try { data = JSON.parse(body); } catch (_) {
      if (status === 403) return 'Действие недоступно. Проверьте режим настройки панели и авторизацию.';
      if (status === 401) return 'Сеанс завершён. Войдите снова.';
      return 'Ответ сервера: HTTP ' + status;
    }
    if (!data || typeof data !== 'object') return 'Ответ сервера: HTTP ' + status;
    const code = data.error || data.status;
    if (status >= 400 && code === 'submitted') return 'Не удалось передать запрос службе.';
    const known = {
      submitted: 'Запрос принят. Ожидается выполнение службой мониторинга.',
      applied: 'Настройки сохранены.',
      noop: 'Изменение не требуется или недоступно в текущем состоянии.',
      ok: 'Операция завершена.',
      installed_but_restart_failed: 'Настройки сохранены, но службу не удалось перезапустить.',
      invalid_mode: 'Недопустимый режим.',
      backup_quota_blocked: 'Достигнут лимит трафика резервного канала.',
      quota_hard_block: 'Переключение запрещено: достигнут лимит трафика резервного канала.',
      state_missing: 'Состояние службы мониторинга недоступно.',
      submission_failed: 'Не удалось передать запрос службе.',
      restart_failed: 'Не удалось перезапустить мониторинг.',
      empty_body: 'Нет данных для сохранения.',
      validation_failed: 'Проверьте значения параметров.',
      csrf_failed: 'Обновите страницу и повторите действие.',
      authentication_required: 'Сеанс завершён. Войдите снова.',
      administrator_not_configured: 'Администратор не настроен.',
      invalid_input: 'Проверьте параметры запроса.',
      error: 'Ошибка выполнения.',
    };
    if (code === 'cooldown') return 'Защита от частых переключений. Подождите ' + Number(data.remaining_seconds || 0) + ' сек.';
    if (code === 'rate_limited') return 'Слишком частые запросы. Повторите через ' + Number(data.retry_after_seconds || 0) + ' сек.';
    let message = known[code] || ('Ответ сервера: HTTP ' + status);
    if (status >= 400 && data.detail && !known[code]) message += ' — ' + String(data.detail);
    if (data.errors && typeof data.errors === 'object') message += ' ' + Object.keys(data.errors).join(', ');
    return message;
  }

  // === /api/config — render JSON into the table body =====================

  window.renderConfigForm = function (event) {
    if (event.detail.failed || !event.detail.xhr) return;
    const body = document.getElementById('config-body');
    let payload;
    try { payload = JSON.parse(event.detail.xhr.responseText); } catch (e) { return; }
    if (!payload || !payload.fields) return;

    const rows = [];
    for (const [key, spec] of Object.entries(payload.fields)) {
      const helpText = escapeHtml(CONFIG_HELP_RU[key] || spec.help || '');
      const k = escapeHtml(key);
      const cur = spec.current === null
        ? '<em class="muted">не задано</em>'
        : escapeHtml(spec.current);
      rows.push(`
        <tr>
          <td><code>${k}</code><div class="muted">${helpText}</div></td>
          <td>${cur}</td>
          <td><input type="number" data-key="${k}" min="${Number(spec.min)}" max="${Number(spec.max)}" aria-label="Новое значение ${k}" /></td>
          <td><span class="muted">[${Number(spec.min)}, ${Number(spec.max)}]</span></td>
        </tr>
      `);
    }
    rows.push(`
      <tr><td colspan="4">
        <button id="config-apply" class="btn-warn" aria-label="Сохранить изменённые параметры">Сохранить настройки</button>
        <span id="config-result" class="muted"></span>
      </td></tr>
    `);
    body.innerHTML = rows.join('');

    document.getElementById('config-apply').addEventListener('click', async () => {
      const inputs = body.querySelectorAll('input[data-key]');
      const changes = {};
      let hasInvalid = false;
      inputs.forEach((el) => {
        if (el.value === '') return;
        // Inline validation: visualise out-of-range values
        if (!el.checkValidity()) {
          el.classList.add('invalid');
          hasInvalid = true;
          return;
        }
        el.classList.remove('invalid');
        changes[el.dataset.key] = Number(el.value);
      });
      const result = document.getElementById('config-result');
      if (hasInvalid) { result.textContent = 'Значения вне допустимого диапазона. Исправьте выделенные поля.'; return; }
      if (!Object.keys(changes).length) { result.textContent = 'Изменения не внесены.'; return; }
      if (!confirm('Сохранить изменения (параметров: ' + Object.keys(changes).length + ') и перезапустить мониторинг?')) return;
      const resp = await fetch('/api/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfCookie() },
        body: JSON.stringify(changes),
      });
      const text = await resp.text();
      result.textContent = formatResult(resp.status, text);
    });
  };

  // === /api/history — render JSON into the table body ====================

  window.renderHistory = function (event) {
    const body = document.getElementById('history-body');
    if (event.detail.failed || !event.detail.xhr) {
      body.innerHTML = '<tr><td colspan="5" class="muted">Журнал недоступен; повторяем запрос.</td></tr>';
      return;
    }
    let payload;
    try { payload = JSON.parse(event.detail.xhr.responseText); } catch (e) { return; }
    if (!payload || !payload.events) return;
    if (!payload.events.length) {
      body.innerHTML = '<tr><td colspan="5" class="muted">Нет событий.</td></tr>';
      return;
    }
    const rows = payload.events.slice(0, 100).map((ev) => {
      const rawReason = ev.reason || '';
      const reason = REASON_RU[rawReason] || rawReason;
      // Failover Event-ID (Correlation-ID): reconstruct this failover across all
      // services. The title is a copy-ready grep command (logs live in files).
      const eid = ev.event_id || '';
      const traceCell = eid
        ? `<td class="trace"><code title="grep FAILOVER_EVENT_ID=${escapeHtml(eid)} /var/log/linux-dual-wan-failover/*.log">${escapeHtml(eid)}</code></td>`
        : '<td class="trace muted">–</td>';
      return `
        <tr>
          <td><time datetime="${escapeHtml(ev.timestamp || '')}">${escapeHtml(fmtTs(ev.timestamp))}</time></td>
          <td>${eventBadge(ev.event_type)}</td>
          <td>${escapeHtml(ev.from_interface || '–')} → ${escapeHtml(ev.to_interface || '–')}</td>
          <td class="reason" title="${escapeHtml(rawReason)}"><code>${escapeHtml(reason)}</code></td>
          ${traceCell}
        </tr>
      `;
    });
    body.innerHTML = rows.join('');
  };

  // === Action-result colouring ===========================================
  // After any POST that targets #action-result, colour the pane by status.

  document.addEventListener('htmx:afterRequest', (event) => {
    const target = event.detail && event.detail.target;
    if (!target || target.id !== 'action-result') return;
    const status = event.detail.xhr ? event.detail.xhr.status : 0;
    target.classList.remove('ok', 'error');
    if (status === 0) return;
    // htmx swaps the response body on 2xx only. Without this the pane keeps its
    // previous text (or stays empty) on 403/409/429 and merely turns red — the
    // button reads as dead. Affects the CSRF-expiry (403) and rate-limit (429)
    // paths as much as the cooldown (409) one.
    if (event.detail.xhr) {
      target.textContent = formatResult(status, event.detail.xhr.responseText);
    }
    target.classList.add(status >= 400 || status === 207 ? 'error' : 'ok');
  });

  // === Diagnostics — POST + read SSE-style chunks via fetch+ReadableStream

  document.addEventListener('DOMContentLoaded', () => {
    const runBtn = document.getElementById('diag-run');
    if (!runBtn) return;
    const out = document.getElementById('diag-output');
    runBtn.addEventListener('click', async () => {
      const tool = document.getElementById('diag-tool').value;
      const target = document.getElementById('diag-target').value.trim();
      const iface = document.getElementById('diag-iface').value;
      const count = document.getElementById('diag-count').value;
      if (!target) { out.textContent = 'Укажите адрес.'; return; }

      out.textContent = `> ${tool} ${target} (${iface || 'по умолчанию'} x${count})\n`;
      runBtn.disabled = true;

      try {
        const resp = await fetch(`/api/diag/${encodeURIComponent(tool)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfCookie() },
          body: JSON.stringify({ target, iface, count: Number(count) }),
        });
        if (!resp.ok || !resp.body) {
          out.textContent += `[Ошибка] HTTP ${resp.status}\n`;
          return;
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let idx;
          while ((idx = buf.indexOf('\n\n')) !== -1) {
            const block = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            const lines = block.split('\n');
            for (const ln of lines) {
              if (ln.startsWith('data: '))            out.textContent += stripAnsi(ln.slice(6)) + '\n';
              else if (ln.startsWith('event: end'))       out.textContent += '[Завершено]\n';
              else if (ln.startsWith('event: error'))     out.textContent += '[Ошибка]\n';
              else if (ln.startsWith('event: truncated')) out.textContent += '[Вывод ограничен]\n';
            }
            out.scrollTop = out.scrollHeight;
          }
        }
      } catch (e) {
        out.textContent += `[Ошибка] ${e}\n`;
      } finally {
        runBtn.disabled = false;
      }
    });
  });
})();

// An expired session should return to the styled sign-in instead of a native prompt.
document.addEventListener('htmx:responseError', function(event) {
  if (event.detail.xhr && event.detail.xhr.status === 401) window.location.assign('/login');
});
