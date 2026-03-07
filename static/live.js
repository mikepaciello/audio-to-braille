/**
 * Audio-to-Braille — Live Session Client
 * ========================================
 * Manages:
 *   - Session setup and source switching (Zoom / JW Conf)
 *   - SSE connection for braille segment streaming
 *   - Segment rendering in aria-live region
 *   - End-of-session final summary display
 *   - Download link generation
 */

(function () {
    'use strict';

    var sessionId = null;
    var eventSource = null;

    // DOM
    var setupSection = document.getElementById('setup-section');
    var sessionSection = document.getElementById('session-section');
    var completeSection = document.getElementById('complete-section');
    var setupForm = document.getElementById('live-setup-form');
    var sourceSelect = document.getElementById('source-select');
    var zoomFields = document.getElementById('zoom-fields');
    var jwconfFields = document.getElementById('jwconf-fields');
    var companionInfo = document.getElementById('companion-info');
    var companionUrl = document.getElementById('companion-url');
    var statusArea = document.getElementById('status-area');
    var brailleOutput = document.getElementById('braille-output');
    var endSessionBtn = document.getElementById('end-session-btn');
    var skipToLatest = document.getElementById('skip-to-latest');
    var finalSummaryArea = document.getElementById('final-summary-area');
    var downloadLinks = document.getElementById('download-links');

    // ── Source switching ──

    sourceSelect.addEventListener('change', function () {
        var isZoom = sourceSelect.value === 'zoom';
        zoomFields.hidden = !isZoom;
        jwconfFields.hidden = isZoom;
    });

    // ── Start session ──

    setupForm.addEventListener('submit', function (e) {
        e.preventDefault();

        var source = sourceSelect.value;
        var meetingUrl = '';
        if (source === 'zoom') {
            meetingUrl = document.getElementById('meeting-url').value.trim();
            if (!meetingUrl) {
                alert('Please enter a Zoom meeting link.');
                return;
            }
        }

        var body = {
            source: source,
            meeting_url: meetingUrl,
            braille_table: document.getElementById('live-braille-table').value,
            summary_model: document.getElementById('live-summary-model').value,
        };

        fetch('/api/live/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        })
            .then(function (r) {
                if (!r.ok) throw new Error('Failed to start session');
                return r.json();
            })
            .then(function (data) {
                sessionId = data.session_id;
                showActiveSession(source);
                connectSSE(sessionId);
            })
            .catch(function (err) {
                alert('Error: ' + err.message);
            });
    });

    function showActiveSession(source) {
        setupSection.hidden = true;
        sessionSection.hidden = false;

        if (source === 'jwconf') {
            companionInfo.hidden = false;
            // The companion capture page URL
            var base = window.location.origin;
            companionUrl.textContent = base + '/api/live/' + sessionId + '/audio-text';
            addStatus('JW Conf mode active. Set up the companion device to begin receiving audio.');
        } else {
            companionInfo.hidden = true;
            addStatus('Zoom bot is joining the meeting. Waiting for transcript data...');
        }
    }

    // ── SSE Connection ──

    function connectSSE(sid) {
        eventSource = new EventSource('/api/live/' + sid + '/events');

        eventSource.addEventListener('braille_segment', function (e) {
            var data = JSON.parse(e.data);
            renderSegment(data);
        });

        eventSource.addEventListener('status', function (e) {
            var data = JSON.parse(e.data);
            addStatus(data.message);
        });

        eventSource.addEventListener('final_summary', function (e) {
            var data = JSON.parse(e.data);
            showComplete(data);
        });

        eventSource.addEventListener('session_ended', function () {
            if (eventSource) {
                eventSource.close();
                eventSource = null;
            }
        });

        eventSource.onerror = function () {
            // Reconnection is handled automatically by EventSource
        };
    }

    // ── Render braille segment ──

    function renderSegment(data) {
        // Remove waiting message on first segment
        var waiting = brailleOutput.querySelector('.waiting-message');
        if (waiting) waiting.remove();

        var block = document.createElement('div');
        block.className = 'segment-block';
        block.id = 'segment-' + data.segment_number;

        var label = document.createElement('span');
        label.className = 'segment-number';
        label.textContent = 'Segment ' + data.segment_number;

        var text = document.createElement('p');
        text.textContent = data.summary_text;

        block.appendChild(label);
        block.appendChild(text);
        brailleOutput.appendChild(block);

        // Show skip-to-latest link after 3+ segments
        if (data.segment_number >= 3) {
            skipToLatest.hidden = false;
            skipToLatest.href = '#segment-' + data.segment_number;
        }

        // Auto-scroll to latest
        brailleOutput.scrollTop = brailleOutput.scrollHeight;
    }

    // ── Status messages ──

    function addStatus(message) {
        var div = document.createElement('div');
        div.className = 'status-message';
        div.textContent = message;
        statusArea.appendChild(div);
    }

    // ── End session ──

    endSessionBtn.addEventListener('click', function () {
        if (!sessionId) return;

        var doFinalPass = document.getElementById('final-pass-checkbox').checked;

        endSessionBtn.disabled = true;
        endSessionBtn.textContent = 'Ending session...';

        fetch('/api/live/' + sessionId + '/end', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                final_pass: doFinalPass,
                summary_style: 'detailed',
            }),
        })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (!doFinalPass || !data.files || Object.keys(data.files).length === 0) {
                    showComplete(data);
                }
                // If final_pass is true, the SSE final_summary event will trigger showComplete
            })
            .catch(function (err) {
                addStatus('Error ending session: ' + err.message);
                endSessionBtn.disabled = false;
                endSessionBtn.textContent = 'End Session';
            });
    });

    // ── Session complete ──

    function showComplete(data) {
        sessionSection.hidden = true;
        completeSection.hidden = false;

        if (data.summary_text) {
            finalSummaryArea.innerHTML =
                '<h3>Final Summary</h3>' +
                '<div class="summary-preview">' + escapeHTML(data.summary_text) + '</div>';
        }

        var files = data.files || {};
        downloadLinks.innerHTML = '';
        for (var key in files) {
            var a = document.createElement('a');
            a.href = '/api/live/' + sessionId + '/download/' + files[key];
            a.textContent = 'Download ' + files[key];
            a.download = files[key];
            downloadLinks.appendChild(a);
        }

        if (eventSource) {
            eventSource.close();
            eventSource = null;
        }
    }

    function escapeHTML(str) {
        var div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    // ── Keyboard shortcut: Ctrl+Shift+L to jump to latest segment ──

    document.addEventListener('keydown', function (e) {
        if (e.ctrlKey && e.shiftKey && e.key === 'L') {
            e.preventDefault();
            var latest = brailleOutput.lastElementChild;
            if (latest) {
                latest.focus();
                latest.scrollIntoView({ behavior: 'smooth' });
            }
        }
    });
})();
