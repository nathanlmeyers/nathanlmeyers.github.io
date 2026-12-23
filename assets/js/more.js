/*
  "more stuff": opens the stats panes (dashboard tiles and the full music
  lists), runs the scheduled next-train tile, and reads out the line chart.
*/
(function () {
  var body = document.body;
  var button = document.getElementById('more-stats');
  var panel = document.getElementById('stats');

  // The same button opens the column ("more stuff") and closes it ("less stuff").
  function setOpen(open) {
    body.classList.toggle('two-col', open);
    button.textContent = open ? 'less stuff' : 'more stuff';
    button.setAttribute('aria-expanded', String(open));
    if (!open) return train.stop();
    train.start();
    // In the stacked (narrow) layout the column opens below the fold; bring it into view.
    if (panel.getBoundingClientRect().top > window.innerHeight * 0.8) {
      var calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      panel.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' });
    }
  }

  button.hidden = false;
  button.addEventListener('click', function () {
    setOpen(!body.classList.contains('two-col'));
  });

  // Each top-ten list shows five entries, and the bike lane chart five years, until
  // its own "more" is pressed. data-more renames that button.
  document.querySelectorAll('.lastfm ol, .bike-miles').forEach(function (list) {
    if (!list.querySelector('.extra')) return;
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'toggle list-more';
    button.textContent = list.dataset.more || 'more';
    button.addEventListener('click', function () {
      list.classList.add('expanded');
      button.remove();
    });
    list.insertAdjacentElement('afterend', button);
  });

  /* Line charts: a hairline follows the pointer (or the arrow keys) to the nearest
     year, and that year's values, read from the chart's hidden table, take the
     place of the year labels under the chart. */
  document.querySelectorAll('.line-chart').forEach(function (chart) {
    var plot = chart.querySelector('.line-plot');
    var years = chart.querySelector('.line-years');
    var heads = chart.querySelectorAll('thead th');
    var rows = chart.querySelectorAll('tbody tr');
    if (!plot || !years || rows.length < 2) return;

    var last = rows.length - 1;
    var active = null;
    var readout = document.createElement('p');
    readout.className = 'line-readout';
    years.appendChild(readout);
    var hair = document.createElement('span');
    hair.className = 'line-hair';
    hair.hidden = true;
    plot.appendChild(hair);

    function show(index) {
      active = Math.max(0, Math.min(last, index));
      hair.style.left = (active * 100 / last) + '%';
      hair.hidden = false;
      var cells = rows[active].children;
      var parts = [cells[0].textContent];
      for (var i = 1; i < cells.length; i++) {
        parts.push(heads[i].textContent + ' ' + cells[i].textContent);
      }
      readout.textContent = parts.join(' \u00b7 ');
      chart.classList.add('reading');
    }

    function hide() {
      active = null;
      hair.hidden = true;
      chart.classList.remove('reading');
    }

    function nearest(event) {
      var box = plot.getBoundingClientRect();
      return Math.round((event.clientX - box.left) / box.width * last);
    }

    plot.tabIndex = 0;
    plot.addEventListener('pointermove', function (event) { show(nearest(event)); });
    plot.addEventListener('pointerdown', function (event) { show(nearest(event)); });
    plot.addEventListener('pointerleave', hide);
    plot.addEventListener('focus', function () { if (active === null) show(last); });
    plot.addEventListener('blur', hide);
    plot.addEventListener('keydown', function (event) {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
      event.preventDefault();
      show((active === null ? last : active) + (event.key === 'ArrowLeft' ? -1 : 1));
    });
  });

  /* Next train, from the published timetable (assets/data/bart.json): it knows
     the schedule and holiday exceptions, not delays. */
  var train = (function () {
    var tile = document.getElementById('bart');
    var timeEl = document.getElementById('bart-time');
    var noteEl = document.getElementById('bart-note');
    var schedule = null;
    var loading = false;
    var timer = null;
    var DAY = 24 * 60;

    // The wall clock in BART's time zone, wherever the visitor is.
    function pacificNow() {
      var parts = {};
      new Intl.DateTimeFormat('en-US', {
        timeZone: 'America/Los_Angeles', hourCycle: 'h23',
        year: 'numeric', month: 'numeric', day: 'numeric',
        hour: 'numeric', minute: 'numeric', second: 'numeric'
      }).formatToParts(new Date()).forEach(function (part) {
        parts[part.type] = parseInt(part.value, 10);
      });
      return {
        date: new Date(Date.UTC(parts.year, parts.month - 1, parts.day)),
        minutes: parts.hour * 60 + parts.minute + parts.second / 60
      };
    }

    function dateKey(date) {
      return date.toISOString().slice(0, 10).replace(/-/g, '');
    }

    // GTFS rules: weekday pattern within a date range, then per-date exceptions.
    function servicesOn(date) {
      var key = dateKey(date);
      var weekday = (date.getUTCDay() + 6) % 7; // Monday = 0, as in calendar.txt
      var ids = Object.keys(schedule.services);
      var exception = schedule.exceptions[key] || {};
      var active = ids.filter(function (id) {
        var s = schedule.services[id];
        return s.days[weekday] && s.start <= key && key <= s.end &&
          (exception.remove || []).indexOf(id) === -1;
      }).concat(exception.add || []);
      if (active.length) return active;
      if (exception.remove) return []; // a day with service explicitly removed

      // Past the end of the feed: fall back to the newest pattern for this weekday.
      var sameDay = ids.filter(function (id) { return schedule.services[id].days[weekday]; });
      var newest = sameDay.reduce(function (max, id) {
        return schedule.services[id].end > max ? schedule.services[id].end : max;
      }, '');
      return sameDay.filter(function (id) { return schedule.services[id].end === newest; });
    }

    // Departures still to come, as minutes from today's midnight. Yesterday's
    // service day is included because its last trains run past midnight.
    function upcoming(now) {
      var found = [];
      [-1, 0, 1].forEach(function (offset) {
        var date = new Date(now.date.getTime() + offset * DAY * 60000);
        servicesOn(date).forEach(function (id) {
          schedule.services[id].trips.forEach(function (trip) {
            var departs = trip[0] + offset * DAY;
            if (departs >= now.minutes) {
              found.push({ departs: departs, arrives: trip[1] + offset * DAY, line: trip[2] });
            }
          });
        });
      });
      return found.sort(function (a, b) { return a.departs - b.departs; });
    }

    function clock(minutes) {
      var m = ((Math.round(minutes) % DAY) + DAY) % DAY;
      var hour = Math.floor(m / 60);
      var minute = m % 60;
      return ((hour + 11) % 12 + 1) + ':' + (minute < 10 ? '0' : '') + minute + (hour < 12 ? ' am' : ' pm');
    }

    function wait(minutes) {
      var whole = Math.ceil(minutes);
      if (whole < 1) return 'now';
      if (whole < 60) return 'in ' + whole + ' min';
      return 'in ' + Math.floor(whole / 60) + ' hr ' + (whole % 60) + ' min';
    }

    function render() {
      if (!schedule) return;
      var now = pacificNow();
      var next = upcoming(now);
      if (!next.length) {
        timeEl.textContent = '--:--';
        noteEl.textContent = 'no trains scheduled';
        return;
      }
      var first = next[0];
      timeEl.textContent = clock(first.departs) + ' · ' + wait(first.departs - now.minutes);
      var note = first.line + ' line, arrives ' + clock(first.arrives);
      if (next[1]) note += ' · then ' + clock(next[1].departs);
      noteEl.textContent = note;
    }

    function start() {
      if (!tile) return;
      if (!schedule && !loading) {
        loading = true;
        noteEl.textContent = 'loading schedule';
        fetch(tile.dataset.src)
          .then(function (response) {
            if (!response.ok) throw new Error(response.status);
            return response.json();
          })
          .then(function (data) { schedule = data; render(); })
          .catch(function () { noteEl.textContent = 'schedule unavailable'; })
          .then(function () { loading = false; });
      }
      render();
      if (!timer) timer = setInterval(render, 15000);
    }

    function stop() {
      clearInterval(timer);
      timer = null;
    }

    return { start: start, stop: stop };
  })();

  // A link to /#stats arrives with the column already open.
  if (location.hash === '#stats') setOpen(true);
})();
