/*
 * Monthly PnL bar chart (Chart.js), shown beside the equity curve on Overview.
 *
 * One bar per month: green for a profitable month, red for a losing one.
 * Colours, fonts and the -$ money format match equity_chart.js so the two
 * charts look like a pair, and it follows the dark/light switch live.
 *
 * Usage (in a page's {% block scripts %}):
 *   <script src="{{ url_for('static', filename='js/monthly_pnl_chart.js') }}"></script>
 *   <script>
 *     renderMonthlyPnlChart('myCanvasId', ['2026-01', '2026-02'], [1234.5, -321], {
 *       title: 'Monthly Net PnL'   // optional
 *     });
 *   </script>
 */
(function () {
    'use strict';

    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
        'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    function isDark() {
        return document.body.getAttribute('data-theme') === 'dark';
    }

    function palette(dark) {
        return {
            green: dark ? '#2ea043' : '#198754',
            red: dark ? '#da3633' : '#dc3545',
            text: dark ? '#e6edf3' : '#212529',
            grid: dark ? '#444444' : '#e0e0e0',
            zeroLine: dark ? '#8b949e' : '#6c757d',
            tooltipBg: dark ? '#161b22' : '#ffffff',
            tooltipBorder: dark ? '#30363d' : '#cccccc'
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

    // 'YYYY-MM' -> 'Mar' (one year shown) or "Mar '26" (several years).
    function shortMonth(key, multiYear) {
        const m = /^(\d{4})-(\d{2})/.exec(key || '');
        if (!m) return key;
        const name = MONTHS[+m[2] - 1];
        return multiYear ? name + " '" + m[1].substring(2) : name;
    }

    // 'YYYY-MM' -> 'March 2026' for the tooltip.
    function longMonth(key) {
        const m = /^(\d{4})-(\d{2})/.exec(key || '');
        if (!m) return key;
        const d = new Date(Date.UTC(+m[1], +m[2] - 1, 1));
        return d.toLocaleString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
    }

    window.renderMonthlyPnlChart = function (canvasId, labels, values, opts) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || typeof Chart === 'undefined') return null;
        opts = opts || {};

        const years = new Set(labels.map((k) => String(k).substring(0, 4)));
        const multiYear = years.size > 1;
        let p = palette(isDark());

        const chart = new Chart(canvas.getContext('2d'), {
            type: 'bar',
            data: {
                labels: labels,
                datasets: [{
                    label: 'Monthly PnL',
                    data: values,
                    backgroundColor: (ctx) => (ctx.raw < 0 ? p.red : p.green),
                    borderRadius: 4,
                    maxBarThickness: 48
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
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
                            title: (items) => (items.length ? longMonth(items[0].label) : ''),
                            label: (ctx) => 'PnL: ' + money(ctx.parsed.y, 2),
                            labelTextColor: (ctx) => (ctx.parsed.y < 0 ? p.red : p.green)
                        }
                    }
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: {
                            color: p.text,
                            font: { size: 11 },
                            autoSkip: true,
                            maxRotation: 0,
                            callback: function (value) {
                                return shortMonth(this.getLabelForValue(value), multiYear);
                            }
                        }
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

        // Live dark/light switch.
        function applyTheme() {
            p = palette(isDark());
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
