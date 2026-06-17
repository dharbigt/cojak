document.addEventListener('DOMContentLoaded', function() {
    // Initialize the map and set its view to an arbitrary location and zoom level
    var map = L.map('map', {
	center: 	[ 40.7580, -73.9855],
	zoom: 		7,            // Initial zoom level
	minZoom: 	4,            // Minimum zoom level (how far out)
	maxZoom: 	8             // Maximum zoom level (how far in)
    });

    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}{r}.png', {
    }).addTo(map);

    // Check if geolocation is available
    if (navigator.geolocation) {
	navigator.geolocation.getCurrentPosition(function(position) {
            // Get user's coordinates
            var lat = position.coords.latitude;
            var lon = position.coords.longitude;

            // Set the map view to the user's location
	    map.setView([lat, lon], 13);

	    var emojiIcon = L.divIcon({
		className: 'emoji-icon', 	// Optional: Add a class for further styling
		html: '<span style="color: #ff8800;">✶</span>', // Inline style to set color and size
		iconSize: [64, 64], 	// Adjust the size of the marker
		iconAnchor: [0, 0], 	// Anchor the emoji to the point on the map
		popupAnchor: [0, 0] 	// Position the popup relative to the marker
	    });

	    
            // Add a marker at the user's location
            L.marker([lat, lon], { icon: emojiIcon}).addTo(map);
	}, function() {
            alert('Unable to retrieve your location');
	});
	
    } else {
	alert('Geolocation is not supported by your browser');
    }
});
