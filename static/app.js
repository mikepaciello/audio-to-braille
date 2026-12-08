/**
 * Audio-to-Braille — Batch Processing Client
 * =============================================
 * Accessible JavaScript with:
 *   - ARIA tabs pattern (arrow key navigation)
 *   - Keyboard-accessible drag & drop
 *   - SSE real-time progress streaming
 *   - Focus management for screen readers
 */

(function () {
    'use strict';

    let selectedFiles = [];
    let activeTab = 'file';

    const form = document.getElementById('upload-form');
    const fileInput = document.getElementById('file-input');
    const dropZone = document.getElementById('drop-zone');
    const fileList = document.getElementById('file-list');
    const transcriptInput = document.getElementById('transcript-input');
    const charCount = document.getElementById('char-count');
    const formErrors = document.getElementById('form-errors');
    const submitBtn = document.getElementById('submit-btn');
    const btnText = submitBtn.querySelector('.btn-text');
    const btnLoading = submitBtn.querySelector('.btn-loading');
    const resultsSection = document.getElementById('results-section');
    const jobsContainer = document.getElementById('jobs-container');
    const tabs = document.querySelectorAll('[role="tab"]');
    const panels = document.querySelectorAll('[role="tabpanel"]');

    // ── Tab Navigation ──

    function switchTab(tabId) {
        const newTab = document.getElementById(tabId);
        if (!newTab) return;

        tabs.forEach(function (t) {
            var isSelected = t.id === tabId;
            t.setAttribute('aria-selected', isSelected);
            t.setAttribute('tabindex', isSelected ? '0' : '-1');
        });

        panels.forEach(function (p) {
            p.hidden = p.getAttribute('aria-labelledby') !== tabId;
        });

        activeTab = tabId === 'tab-file' ? 'file' : 'text';
        newTab.focus();
    }

    tabs.forEach(function (tab) {
        tab.addEventListener('click', function () {
            switchTab(tab.id);
        });

        tab.addEventListener('keydown', function (e) {
            var tabArray = Array.from(tabs);
            var idx = tabArray.indexOf(tab);
            if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                e.preventDefault();
                var next = e.key === 'ArrowRight'
                    ? tabArray[(idx + 1) % tabArray.length]
                    : tabArray[(idx - 1 + tabArray.length) % tabArray.length];
                switchTab(next.id);
            }
        });
    });

    // ── File Input ──

    fileInput.addEventListener('change', function () {
        selectedFiles = Array.from(fileInput.files);
        updateFileList();
    });

    // Drag & drop
    dropZone.addEventListener('dragover', function (e) {
        e.preventDefault();
        dropZone.classList.add('drag-over');
    });

    dropZone.addEventListener('dragleave', function () {
        dropZone.classList.remove('drag-over');
    });

    dropZone.addEventListener('drop', function (e) {
        e.preventDefault();
        dropZone.classList.remove('drag-over');
        if (e.dataTransfer.files.length) {
            selectedFiles = Array.from(e.dataTransfer.files);
            updateFileList();
        }
    });

    function updateFileList() {
        fileList.innerHTML = '';
        if (selectedFiles.length === 0) {
            fileList.hidden = true;
            return;
        }
        fileList.hidden = false;
        selectedFiles.forEach(function (f) {
            var li = document.createElement('li');
            var sizeMB = (f.size / (1024 * 1024)).toFixed(1);
            li.textContent = f.name + ' (' + sizeMB + ' MB)';
            fileList.appendChild(li);
        });
    }

    // ── Character Count ──

    if (transcriptInput) {
        transcriptInput.addEventListener('input', function () {
            charCount.textContent = transcriptInput.value.length.toLocaleString() + ' / 100,000 characters';
        });
    }

    // ── Form Submission ──

    form.addEventListener('submit', function (e) {
        e.preventDefault();
        formErrors.hidden = true;

        var formData = new FormData();
        formData.append('summary_style', form.querySelector('[name="summary_style"]').value);
        formData.append('braille_table', form.querySelector('[name="braille_table"]').value);

        if (activeTab === 'file') {
            if (selectedFiles.length === 0) {
                showError('Please select a file to convert.');
                return;
            }
            formData.append('file', selectedFiles[0]);
        } else {
            var text = transcriptInput.value.trim();
            if (!text) {
                showError('Please paste some text to convert.');
                return;
            }
            formData.append('transcript_text', text);
        }

        submitBtn.disabled = true;
        btnText.hidden = true;
        btnLoading.hidden = false;

        fetch('/api/upload', { method: 'POST', body: formData })
            .then(function (resp) {
                if (!resp.ok) throw new Error('Upload failed');
                return resp.json();
            })
            .then(function (data) {
                startJobTracking(data.job_id);
            })
            .catch(function (err) {
                showError('Upload failed: ' + err.message);
            })
            .finally(function () {
                submitBtn.disabled = false;
                btnText.hidden = false;
                btnLoading.hidden = true;
            });
    });

    function showError(msg) {
        formErrors.textContent = msg;
        formErrors.hidden = false;
        formErrors.focus();
    }

    // ── Job Tracking via SSE ──

    function startJobTracking(jobId) {
        resultsSection.hidden = false;

        var card = document.createElement('div');
        card.className = 'job-card';
        card.id = 'job-' + jobId;
        card.innerHTML =
            '<h3>Processing...</h3>' +
            '<div class="progress-bar-container">' +
            '  <div class="progress-bar" style="width: 0%"></div>' +
            '</div>' +
            '<p class="progress-message">Starting...</p>';
        jobsContainer.prepend(card);
        card.focus();

        followJob(jobId);
    }

    // Follow a job's progress over Server-Sent Events. If the stream drops,
    // the browser reconnects on its own; if it cannot reconnect, poll.
    function followJob(jobId) {
        var finished = false;
        var pollTimer = null;
        var es = new EventSource('/api/jobs/' + jobId + '/events');

        function handle(data) {
            if (finished || !data || data.keepalive) return;
            updateJobCard(jobId, data);
            if (data.status === 'complete' || data.status === 'error') {
                finished = true;
                es.close();
                if (pollTimer) clearInterval(pollTimer);
            }
        }

        function poll() {
            fetch('/api/jobs/' + jobId)
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(handle)
                .catch(function () { /* try again on the next tick */ });
        }

        es.onmessage = function (event) {
            handle(JSON.parse(event.data));
        };
        es.onerror = function () {
            // CLOSED means the browser has given up reconnecting.
            if (!finished && es.readyState === EventSource.CLOSED && !pollTimer) {
                pollTimer = setInterval(poll, 3000);
                poll();
            }
        };
    }

    function updateJobCard(jobId, data) {
        var card = document.getElementById('job-' + jobId);
        if (!card) return;

        var bar = card.querySelector('.progress-bar');
        var msg = card.querySelector('.progress-message');
        bar.style.width = data.progress + '%';
        msg.textContent = data.progress_message;

        if (data.status === 'complete') {
            card.querySelector('h3').textContent = 'Complete';

            // Build download links
            fetch('/api/jobs/' + jobId)
                .then(function (r) { return r.json(); })
                .then(function (job) {
                    var linksDiv = document.createElement('div');
                    linksDiv.className = 'download-links';
                    var files = job.result_files || {};
                    for (var key in files) {
                        var a = document.createElement('a');
                        a.href = '/api/jobs/' + jobId + '/download/' + files[key];
                        a.textContent = 'Download ' + files[key];
                        a.download = files[key];
                        linksDiv.appendChild(a);
                    }
                    card.appendChild(linksDiv);

                    if (job.summary_preview) {
                        var preview = document.createElement('div');
                        preview.className = 'summary-preview';
                        preview.textContent = job.summary_preview + '...';
                        card.appendChild(preview);
                    }
                });
        } else if (data.status === 'error') {
            card.querySelector('h3').textContent = 'Error';
            msg.textContent = data.error || 'An error occurred.';
        }
    }
})();
