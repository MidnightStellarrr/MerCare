(function () {
    const pharmacies = JSON.parse(document.getElementById('pharmacy-data').textContent);
    const saved = JSON.parse(document.getElementById('saved-location').textContent);
    const list = document.getElementById('pharmacy-list');
    const status = document.getElementById('finder-status');

    const map = L.map('finder-map').setView([7.0707, 125.6087], 12);   // Davao City
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        referrerPolicy: 'origin'
    }).addTo(map);

    let userMarker = null;

    pharmacies.forEach(function (p) {
        const popup = document.createElement('div');
        popup.textContent = p.name;
        p.marker = L.marker([p.lat, p.lon]).addTo(map).bindPopup(popup);
    });

    function showAll() {
        if (pharmacies.length) {
            map.fitBounds(pharmacies.map(function (p) { return [p.lat, p.lon]; }),
                          { padding: [40, 40], maxZoom: 15 });
        }
    }

    function add(parent, tag, text, className) {
        const el = document.createElement(tag);
        el.textContent = text;
        if (className) el.className = className;
        parent.appendChild(el);
        return el;
    }

    function render(user) {
        list.textContent = '';
        if (!pharmacies.length) {
            add(list, 'p', 'No pharmacies have set their map location yet.');
            return;
        }

        const items = pharmacies.map(function (p) {
            const km = user ? map.distance(user, [p.lat, p.lon]) / 1000 : null;
            return { p: p, km: km };
        });
        items.sort(function (a, b) {
            return user ? a.km - b.km : a.p.name.localeCompare(b.p.name);
        });

        items.forEach(function (item) {
            const p = item.p;
            const card = add(list, 'article', '', 'pharmacy-card');
            add(card, 'h2', p.name);
            if (user) add(card, 'strong', item.km.toFixed(1) + ' km away (straight line)');
            add(card, 'p', p.address);
            add(card, 'p', 'Phone: ' + p.phone);
            add(card, 'p', p.delivery ? 'Delivery up to ' + p.radius + ' km' : 'Pickup only');
            if (p.delivery && user) {
                add(card, 'p', item.km <= p.radius ? 'This location is within delivery range'
                                                   : 'This location is outside delivery range');
            }

            const actions = add(card, 'div', '', 'card-actions');
            const show = add(actions, 'button', 'Show on Map');
            show.type = 'button';
            show.addEventListener('click', function () {
                map.setView([p.lat, p.lon], 17);
                p.marker.openPopup();
            });

            if (p.count > 0) {
                const link = add(actions, 'a', 'View Products (' + p.count + ')');
                link.href = p.url;
            } else {
                add(actions, 'span', 'No products available yet');
            }
        });
    }

    function useLocation(lat, lon, message) {
        if (userMarker) userMarker.remove();
        userMarker = L.circleMarker([lat, lon], {
            radius: 8, color: '#fff', weight: 2, fillColor: '#1976d2', fillOpacity: 1
        }).addTo(map).bindPopup('Your location');
        map.setView([lat, lon], 14);
        status.textContent = message;
        render([lat, lon]);
    }

    function fallback() {
        if (saved) {
            useLocation(saved[0], saved[1], 'Sorted by distance from your saved delivery location.');
        } else {
            status.textContent = 'Location unavailable. Showing pharmacies by name.';
            render(null);
            showAll();
        }
    }

    function locate() {
        if (!navigator.geolocation) { fallback(); return; }
        status.textContent = 'Getting your location...';
        navigator.geolocation.getCurrentPosition(
            function (pos) {
                useLocation(pos.coords.latitude, pos.coords.longitude,
                            'Sorted by distance from your current location.');
            },
            fallback,
            { timeout: 10000 }
        );
    }

    document.getElementById('locate-btn').addEventListener('click', locate);

    render(null);   // show the list while waiting for the location
    showAll();
    locate();
})();