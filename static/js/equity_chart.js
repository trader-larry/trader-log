/*
 * Shared equity-curve line chart (Chart.js).
 *
 * Used by Overview, Monthly Recap and Annual Recap so they look and behave
 * the same. Anything above $0 is green, anything below $0 is red: both the
 * line and the shaded area split exactly at the zero line, even mid-segment.
 *
 * Usage (in a page's {% block scripts %}):
 *   <script src="{{ url_for('static', filename='js/equity_chart.js') }}"></script>
 *   <script>
 *     renderEquityChart('myCanvasId', {{ labels_json | safe }}, {{ values_json | safe }}, {
 *       title: 'Cumulative Net PnL',   // optional, '' or left out = no title
 *       tension: 0.3,                  // optional line smoothing
 *       xLabel: 'month-day',           // optional: 'month-day' (MM-DD) or 'year-month' (YYYY-MM)
 *       xMaxTicks: 10,                 // optional
 *       xRotation: 60,                 // optional, fixed label angle
 *       timeAxis: true                 // optional: space points by real date
 *     });
 *
 * timeAxis: by default every point gets the same width on the x axis. With
 * timeAxis: true the x axis is a real timeline instead, so a year that has
 * only one point (e.g. a manual yearly summary) takes a year of width, the
 * same as a year with hundreds of daily points. Labels go on Jan 1 of each
 * year (or the 1st of the month for short ranges). Dates must be YYYY-MM-DD.
 *   </script>
 */
(function () {
    'use strict';

    function isDark() {
        return document.body.getAttribute('data-theme') === 'dark';
    }

    function palette(dark) {
        return {
            green: dark ? '#2ea043' : '#198754',
            red: dark ? '#da3633' : '#dc3545',
            greenFill: dark ? 'rgba(46, 160, 67, 0.15)' : 'rgba(25, 135, 84, 0.12)',
            redFill: dark ? 'rgba(218, 54, 51, 0.15)' : 'rgba(220, 53, 69, 0.12)',
            text: dark ? '#e6edf3' : '#212529',
            grid: dark ? '#444444' : '#e0e0e0',
            zeroLine: dark ? '#8b949e' : '#6c757d',
            tooltipBg: dark ? '#161b22' : '#ffffff',
            tooltipBorder: dark ? '#30363d' : '#cccccc',
            hoverBorder: dark ? '#0d1117' : '#ffffff'
        };
    }

    // -$1,234.56 style (minus before the dollar sign).
    function money(value, decimals) {
        const v = Number(value) || 0;
        const body = Math.abs(v).toLocaleString('en-US', {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals === 0 ? 2 : decimals
        });
        return (v < 0 ? '-$' : '$') + body;
    }

    // Line colour: a vertical gradient with a hard switch from green to red
    // exactly at the $0 pixel, so a segment that crosses zero changes colour
    // where it crosses instead of being all one colour.
    function splitAtZero(context, p) {
        const chart = context.chart;
        const area = chart.chartArea;
        const yScale = chart.scales.y;
        if (!area || !yScale) return p.green;   // first layout pass
        const height = area.bottom - area.top;
        if (height <= 0) return p.green;
        let stop = (yScale.getPixelForValue(0) - area.top) / height;
        stop = Math.min(Math.max(stop, 0), 1);
        const g = chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
        g.addColorStop(0, p.green);
        g.addColorStop(stop, p.green);
        g.addColorStop(stop, p.red);
        g.addColorStop(1, p.red);
        return g;
    }

    function shortLabel(label, mode) {
        if (!label || typeof label !== 'string') return label;
        if (mode === 'month-day' && label.length >= 10) return label.substring(5);
        if (mode === 'year-month' && label.length >= 7) return label.substring(0, 7);
        return label;
    }

    // 'YYYY-MM-DD' -> ms since epoch (UTC), or NaN.
    function dateToMs(label) {
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(label || '');
        return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN;
    }

    function msToDate(ms) {
        return new Date(ms).toISOString().substring(0, 10);
    }

    // Tick positions for a timeline: Jan 1 of each year, or the 1st of every
    // N months for shorter ranges, keeping at most maxTicks labels.
    function timeTicks(minMs, maxMs, maxTicks) {
        const start = new Date(minMs);
        const end = new Date(maxMs);
        const months = (end.getUTCFullYear() - start.getUTCFullYear()) * 12 +
            (end.getUTCMonth() - start.getUTCMonth());
        const steps = [1, 2, 3, 6, 12, 24, 60];
        let step = steps.find((s) => months / s <= maxTicks) || 120;
        if (months > 24 && step < 12) step = 12;   // long ranges: whole years only
        const ticks = [];
        let y = start.getUTCFullYear();
        let mo = step >= 12 ? 0 : Math.floor(start.getUTCMonth() / step) * step;
        for (;;) {
            const t = Date.UTC(y, mo, 1);
            if (t > maxMs) break;
            if (t >= minMs) ticks.push({ value: t, yearly: step >= 12 });
            mo += step;
            while (mo >= 12) { mo -= 12; y += 1; }
        }
        return ticks;
    }

    window.renderEquityChart = function (canvasId, labels, values, opts) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || typeof Chart === 'undefined') return null;
        opts = opts || {};

        const timeAxis = !!opts.timeAxis;
        let data = values;
        if (timeAxis) {
            data = labels.map((d, i) => ({ x: dateToMs(d), y: values[i] }))
                .filter((pt) => !isNaN(pt.x));
        }

        let p = palette(isDark());

        const xTicks = {
            color: p.text,
            autoSkip: true,
            maxTicksLimit: opts.xMaxTicks || 10,
            font: { size: 11 },
            callback: function (value) {
                return shortLabel(this.getLabelForValue(value), opts.xLabel);
            }
        };
        if (opts.xRotation !== undefined) {
            xTicks.minRotation = opts.xRotation;
            xTicks.maxRotation = opts.xRotation;
        }

        let xScale = {
            grid: { display: false },
            ticks: xTicks
        };
        if (timeAxis && data.length) {
            const minMs = data[0].x;
            const maxMs = data[data.length - 1].x;
            xScale = {
                type: 'linear',
                min: minMs,
                max: maxMs,
                grid: { display: false },
                // Put labels on real calendar dates instead of round numbers.
                afterBuildTicks: (axis) => {
                    axis.ticks = timeTicks(minMs, maxMs, opts.xMaxTicks || 10)
                        .map((t) => ({ value: t.value, yearly: t.yearly }));
                },
                ticks: {
                    color: p.text,
                    font: { size: 11 },
                    autoSkip: false,
                    callback: function (value, index, ticks) {
                        const d = msToDate(value);
                        const t = ticks[index];
                        return t && t.yearly ? d.substring(0, 4) : d.substring(0, 7);
                    }
                }
            };
            if (opts.xRotation !== undefined) {
                xScale.ticks.minRotation = opts.xRotation;
                xScale.ticks.maxRotation = opts.xRotation;
            }
        }

        const chart = new Chart(canvas.getContext('2d'), {
            type: 'line',
            data: {
                labels: timeAxis ? undefined : labels,
                datasets: [{
                    label: 'Equity Balance',
                    data: data,
                    borderColor: (ctx) => splitAtZero(ctx, p),
                    fill: {
                        target: 'origin',
                        above: p.greenFill,
                        below: p.redFill
                    },
                    tension: opts.tension !== undefined ? opts.tension : 0.3,
                    borderWidth: 2,
                    pointRadius: 0,
                    pointHoverRadius: 6,
                    pointHoverBackgroundColor: (ctx) => (ctx.parsed.y < 0 ? p.red : p.green),
                    pointHoverBorderColor: () => p.hoverBorder,
                    pointHoverBorderWidth: 2
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: timeAxis
                    ? { mode: 'nearest', axis: 'x', intersect: false }
                    : { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: false },
                    title: {
                        display: !!opts.title,
                        text: opts.title || '',
                        color: p.text,
                        font: { size: 16, weight: 'bold' },
                        padding: { top: 10, bottom: 15 }
                    },
                    tooltip: {
                        backgroundColor: p.tooltipBg,
                        titleColor: p.text,
                        bodyColor: p.text,
                        borderColor: p.tooltipBorder,
                        borderWidth: 1,
                        padding: 12,
                        cornerRadius: 6,
                        displayColors: false,
                        callbacks: {
                            title: (items) => (timeAxis && items.length
                                ? msToDate(items[0].parsed.x)
                                : (items.length ? items[0].label : '')),
                            label: (ctx) => 'Equity: ' + money(ctx.parsed.y, 2),
                            labelTextColor: (ctx) => (ctx.parsed.y < 0 ? p.red : p.text)
                        }
                    }
                },
                scales: {
                    x: xScale,
                    y: {
                        grid: {
                            // Make the $0 line stand out from the other grid lines.
                            color: (ctx) => (ctx.tick && ctx.tick.value === 0 ? p.zeroLine : p.grid),
                            lineWidth: (ctx) => (ctx.tick && ctx.tick.value === 0 ? 1.5 : 1)
                        },
                        ticks: {
                            color: p.text,
                            font: { size: 11 },
                            callback: (v) => money(v, 0)
                        }
                    }
                }
            }
        });

        // Live dark/light switch: colours above are read from `p` each draw.
        function applyTheme() {
            p = palette(isDark());
            const ds = chart.data.datasets[0];
            ds.fill.above = p.greenFill;
            ds.fill.below = p.redFill;
            const o = chart.options;
            o.plugins.title.color = p.text;
            o.plugins.tooltip.backgroundColor = p.tooltipBg;
            o.plugins.tooltip.titleColor = p.text;
            o.plugins.tooltip.bodyColor = p.text;
            o.plugins.tooltip.borderColor = p.tooltipBorder;
            o.scales.x.ticks.color = p.text;
            o.scales.y.ticks.color = p.text;
            chart.update();
        }

        new MutationObserver(applyTheme).observe(document.body, {
            attributes: true,
            attributeFilter: ['data-theme']
        });

        return chart;
    };
})();
