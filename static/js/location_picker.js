/* Reusable map pin picker: search, click the map, drag the pin, or use my location. */
(function () {
    document.querySelectorAll('.loc-picker').forEach(function (box) {
        const latInput = document.querySelector(box.dataset.lat);
        const lngInput = document.querySelector(box.dataset.lng);
        const searchInput = box.querySelector('.loc-search-input');
        const status = box.querySelector('.loc-status');

        const hasPin = latInput.value && lngInput.value;
        const start = hasPin ? [parseFloat(latInput.value), parseFloat(lngInput.value)] : [14.5995, 120.9842];

        const map = L.map(box.querySelector('.loc-map'), { scrollWheelZoom: false }).setView(start, hasPin ? 16 : 12);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
            referrerPolicy: 'origin'
        }).addTo(map);

        let marker = null;

        function save(lat, lng) {
            latInput.value = lat.toFixed(6);
            lngInput.value = lng.toFixed(6);
        }

        function setPin(lat, lng, zoom) {
            if (!marker) {
                marker = L.marker([lat, lng], { draggable: true }).addTo(map);
                marker.on('dragend', function () {
                    const p = marker.getLatLng();
                    save(p.lat, p.lng);
                });
            } else {
                marker.setLatLng([lat, lng]);
            }
            save(lat, lng);
            if (zoom) map.setView([lat, lng], zoom);
        }

        if (hasPin) setPin(start[0], start[1]);

        map.on('click', function (e) { setPin(e.latlng.lat, e.latlng.lng); });

        function search() {
            const q = searchInput.value.trim();
            if (!q) return;
            status.textContent = 'Searching...';
            fetch(box.dataset.searchUrl + '?q=' + encodeURIComponent(q))
                .then(function (r) { return r.json(); })
                .then(function (data) {
                    if (!data.found) {
                        status.textContent = 'No match found. Click the map to place the pin yourself.';
                        return;
                    }
                    setPin(data.lat, data.lon, 17);
                    status.textContent = 'Found: ' + data.label + '. Drag the pin if it is off.';
                })
                .catch(function () {
                    status.textContent = 'Search is unavailable. Click the map to place the pin.';
                });
        }

        box.querySelector('.loc-search-btn').addEventListener('click', search);
        searchInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); search(); }
        });

        box.querySelector('.loc-here-btn').addEventListener('click', function () {
            if (!navigator.geolocation) { status.textContent = 'Your browser cannot share its location.'; return; }
            navigator.geolocation.getCurrentPosition(
                function (pos) { setPin(pos.coords.latitude, pos.coords.longitude, 17); status.textContent = 'Using your current location.'; },
                function () { status.textContent = 'Could not get your location. Search or click the map instead.'; }
            );
        });
    });
})();