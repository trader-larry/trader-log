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
 *       xRotation: 60                  // optional, fixed label angle
 *     });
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

    window.renderEquityChart = function (canvasId, labels, values, opts) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || typeof Chart === 'undefined') return null;
        opts = opts || {};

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

        const chart = new Chart(canvas.getContext('2d'), {
            type: 'line',
            data: {
                labels: labels,
                datasets: [{
                    label: 'Equity Balance',
                    data: values,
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
                    pointHoverBackgroundColor: (ctx) => (ctx.raw < 0 ? p.red : p.green),
                    pointHoverBorderColor: () => p.hoverBorder,
                    pointHoverBorderWidth: 2
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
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
                            label: (ctx) => 'Equity: ' + money(ctx.parsed.y, 2),
                            labelTextColor: (ctx) => (ctx.parsed.y < 0 ? p.red : p.text)
                        }
                    }
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: xTicks
                    },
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
