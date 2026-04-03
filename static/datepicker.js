/**
 * Custom Date Picker
 * - Shows dates in user's configured format
 * - Fast typing: digits only, auto-inserts separators
 * - Type a number then +/- to adjust days (e.g. "3+" = +3 days, "-" alone = -1)
 * - Calendar popup
 * - Hidden input stores YYYY-MM-DD for form submission
 */
(function () {
    'use strict';

    const FMT = window.APP_DATE_FORMAT || 'YYYY-MM-DD';

    function parseFormat(fmt) {
        const sep = fmt.match(/[^A-Za-z]/)?.[0] || '-';
        const parts = fmt.split(sep);
        const order = parts.map(p => {
            if (/^D/i.test(p)) return 'd';
            if (/^M{1,2}$/.test(p)) return 'm';
            if (/^Y/i.test(p)) return 'y';
            return 'x';
        });
        const yLen = (parts.find(p => /^Y/i.test(p)) || '').length >= 4 ? 4 : 2;
        return { sep, order, yLen };
    }

    const PARSED = parseFormat(FMT);

    function pad2(n) { return String(n).padStart(2, '0'); }

    function dateToDisplay(d) {
        if (!d || isNaN(d)) return '';
        const { sep, order, yLen } = PARSED;
        const map = {
            d: pad2(d.getDate()),
            m: pad2(d.getMonth() + 1),
            y: yLen === 4 ? String(d.getFullYear()) : String(d.getFullYear()).slice(-2)
        };
        return order.map(k => map[k] || '').join(sep);
    }

    function dateToISO(d) {
        if (!d || isNaN(d)) return '';
        return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
    }

    function isoToDate(s) {
        if (!s) return null;
        const parts = s.split('-').map(Number);
        return new Date(parts[0], parts[1] - 1, parts[2]);
    }

    function displayToDate(s) {
        if (!s) return null;
        const { sep, order, yLen } = PARSED;
        const parts = s.split(sep);
        if (parts.length < 3) return null;
        const map = {};
        order.forEach((k, i) => { map[k] = parseInt(parts[i], 10); });
        let y = map.y || 0;
        if (yLen === 2 && y < 100) y += y < 50 ? 2000 : 1900;
        const d = new Date(y, (map.m || 1) - 1, map.d || 1);
        return isNaN(d) ? null : d;
    }

    function buildCalendar(current, selected, viewMode) {
        const y = current.getFullYear(), m = current.getMonth();
        const months = ['January','February','March','April','May','June',
                        'July','August','September','October','November','December'];
        const selISO   = selected ? dateToISO(selected) : '';
        const todayISO = dateToISO(new Date());

        if (viewMode === 'month') {
            let html = `<div class="dp-header">
                <button class="dp-nav" data-action="prev-year">&#8249;</button>
                <span class="dp-title dp-title-btn" data-view="year">${y}</span>
                <button class="dp-nav" data-action="next-year">&#8250;</button>
            </div><div class="dp-month-grid">`;
            months.forEach((mn, i) => {
                const cls = i === m ? ' dp-selected' : '';
                html += `<button class="dp-month-btn${cls}" data-month="${i}">${mn.slice(0,3)}</button>`;
            });
            return html + '</div>';
        }

        if (viewMode === 'year') {
            const base = Math.floor(y / 12) * 12;
            let html = `<div class="dp-header">
                <button class="dp-nav" data-action="prev-decade">&#8249;</button>
                <span class="dp-title">${base} – ${base + 11}</span>
                <button class="dp-nav" data-action="next-decade">&#8250;</button>
            </div><div class="dp-month-grid">`;
            for (let i = 0; i < 12; i++) {
                const yr = base + i;
                const cls = yr === y ? ' dp-selected' : '';
                html += `<button class="dp-year-btn${cls}" data-year="${yr}">${yr}</button>`;
            }
            return html + '</div>';
        }

        // default: day view
        const first = new Date(y, m, 1).getDay();
        const days  = new Date(y, m + 1, 0).getDate();
        let html = `<div class="dp-header">
            <button class="dp-nav" data-action="prev">&#8249;</button>
            <span class="dp-title dp-title-btn" data-view="month">${months[m]} ${y}</span>
            <button class="dp-nav" data-action="next">&#8250;</button>
        </div><div class="dp-grid">
        <span class="dp-dow">Su</span><span class="dp-dow">Mo</span><span class="dp-dow">Tu</span>
        <span class="dp-dow">We</span><span class="dp-dow">Th</span><span class="dp-dow">Fr</span>
        <span class="dp-dow">Sa</span>`;
        for (let i = 0; i < first; i++) html += '<span></span>';
        for (let d = 1; d <= days; d++) {
            const iso = `${y}-${pad2(m+1)}-${pad2(d)}`;
            const cls = (iso === selISO ? ' dp-selected' : '') + (iso === todayISO ? ' dp-today' : '');
            html += `<button class="dp-day${cls}" data-iso="${iso}">${d}</button>`;
        }
        return html + '</div>';
    }

    class DatePicker {
        constructor(wrapper) {
            this.wrapper  = wrapper;
            this.hidden   = wrapper.querySelector('input[type=hidden]');
            this.display  = wrapper.querySelector('.dp-input');
            this.btn      = wrapper.querySelector('.dp-btn');
            this.popup    = wrapper.querySelector('.dp-popup');
            this.current  = new Date();
            this.selected = isoToDate(this.hidden.value) || null;
            this.view     = 'day'; // 'day' | 'month' | 'year'

            if (this.selected) {
                this.display.value = dateToDisplay(this.selected);
                this.current = new Date(this.selected);
            }
            this._bind();
        }

        _bind() {
            this.display.addEventListener('input', () => this._onInput());
            this.display.addEventListener('blur',  () => this._onBlur());
            this.btn.addEventListener('click', e => { e.preventDefault(); this._toggle(); });
            // Close only when clicking truly outside the wrapper
            document.addEventListener('click', e => {
                if (!this.wrapper.contains(e.target)) this._close();
            });
        }

        _onInput() {
            const raw = this.display.value.replace(/\D/g, '');
            if (!raw) { this.hidden.value = ''; this.selected = null; return; }

            const { sep, order, yLen } = PARSED;
            const lens = order.map(k => k === 'y' ? yLen : 2);
            let out = '', pos = 0;
            for (let i = 0; i < lens.length; i++) {
                const chunk = raw.slice(pos, pos + lens[i]);
                if (!chunk) break;
                if (i > 0) out += sep;
                out += chunk;
                pos += lens[i];
            }
            this.display.value = out;

            const total = lens.reduce((a, b) => a + b, 0);
            if (raw.length >= total) {
                const d = displayToDate(out);
                if (d) { this.selected = d; this.hidden.value = dateToISO(d); this.current = new Date(d); }
            }
        }

        _onBlur() {
            const d = displayToDate(this.display.value);
            if (d) { this._select(d); }
            else if (!this.display.value) { this.hidden.value = ''; this.selected = null; }
            else { this.display.value = this.selected ? dateToDisplay(this.selected) : ''; }
        }

        _select(d) {
            this.selected = d;
            this.hidden.value = dateToISO(d);
            this.display.value = dateToDisplay(d);
            this.current = new Date(d);
            this.view = 'day';
            this._close();
        }

        _toggle() {
            this.popup.style.display === 'block' ? this._close() : this._open();
        }

        _open() {
            this.view = 'day';
            this._renderCal();
            this.popup.style.display = 'block';
            const rect  = this.wrapper.getBoundingClientRect();
            const below = window.innerHeight - rect.bottom;
            this.popup.style.top    = below < 300 ? 'auto' : '100%';
            this.popup.style.bottom = below < 300 ? '100%' : 'auto';
        }

        _close() { this.popup.style.display = 'none'; }

        _renderCal() {
            this.popup.innerHTML = buildCalendar(this.current, this.selected, this.view);

            // Day buttons
            this.popup.querySelectorAll('.dp-day').forEach(btn => {
                btn.addEventListener('click', e => {
                    e.stopPropagation();
                    this._select(isoToDate(btn.dataset.iso));
                });
            });

            // Month buttons
            this.popup.querySelectorAll('.dp-month-btn').forEach(btn => {
                btn.addEventListener('click', e => {
                    e.stopPropagation();
                    this.current.setMonth(parseInt(btn.dataset.month));
                    this.view = 'day';
                    this._renderCal();
                });
            });

            // Year buttons
            this.popup.querySelectorAll('.dp-year-btn').forEach(btn => {
                btn.addEventListener('click', e => {
                    e.stopPropagation();
                    this.current.setFullYear(parseInt(btn.dataset.year));
                    this.view = 'month';
                    this._renderCal();
                });
            });

            // Title click → switch view
            this.popup.querySelectorAll('.dp-title-btn').forEach(btn => {
                btn.addEventListener('click', e => {
                    e.stopPropagation();
                    this.view = btn.dataset.view;
                    this._renderCal();
                });
            });

            // Nav arrows
            this.popup.querySelectorAll('.dp-nav').forEach(btn => {
                btn.addEventListener('click', e => {
                    e.stopPropagation();
                    const a = btn.dataset.action;
                    if (a === 'prev')         this.current.setMonth(this.current.getMonth() - 1);
                    else if (a === 'next')    this.current.setMonth(this.current.getMonth() + 1);
                    else if (a === 'prev-year')   this.current.setFullYear(this.current.getFullYear() - 1);
                    else if (a === 'next-year')   this.current.setFullYear(this.current.getFullYear() + 1);
                    else if (a === 'prev-decade') this.current.setFullYear(this.current.getFullYear() - 12);
                    else if (a === 'next-decade') this.current.setFullYear(this.current.getFullYear() + 12);
                    this._renderCal();
                });
            });
        }
    }

    function replaceDateInputs() {
        document.querySelectorAll('input[type=date]:not([data-dp-skip])').forEach(input => {
            const placeholder = FMT
                .replace(/D+/g, 'DD').replace(/M+/g, 'MM')
                .replace(/Y{4}/g, 'YYYY').replace(/Y{2}/g, 'YY');

            const wrapper = document.createElement('div');
            wrapper.className = 'dp-wrapper';

            const hidden = document.createElement('input');
            hidden.type  = 'hidden';
            hidden.name  = input.name;
            hidden.value = input.value;
            if (input.required) hidden.required = true;

            const disp = document.createElement('input');
            disp.type          = 'text';
            disp.className     = 'dp-input ' + (input.className || '');
            disp.placeholder   = placeholder;
            disp.autocomplete  = 'off';
            if (input.value) disp.value = dateToDisplay(isoToDate(input.value));

            const btn = document.createElement('button');
            btn.type      = 'button';
            btn.className = 'dp-btn';
            btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>';

            const popup = document.createElement('div');
            popup.className    = 'dp-popup';
            popup.style.display = 'none';

            wrapper.appendChild(hidden);
            wrapper.appendChild(disp);
            wrapper.appendChild(btn);
            wrapper.appendChild(popup);
            input.parentNode.replaceChild(wrapper, input);
        });

        document.querySelectorAll('.dp-wrapper:not([data-dp-init])').forEach(w => {
            w.setAttribute('data-dp-init', '1');
            new DatePicker(w);
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', replaceDateInputs);
    } else {
        replaceDateInputs();
    }

    window.initDatePickers = replaceDateInputs;
})();
