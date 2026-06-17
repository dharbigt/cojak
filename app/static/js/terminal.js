document.addEventListener('DOMContentLoaded', function() {
    if ('geolocation' in navigator) {
        navigator.geolocation.getCurrentPosition(success, error);
    } else {
        console.log('Geolocation is not available.');
        // Use default coordinates or handle accordingly
    }

    function success(position) {
        const latitude = position.coords.latitude;
        const longitude = position.coords.longitude;

        // Retrieve the CSRF token from the meta tag
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');

        // Send coordinates to the server
        fetch('/exchange', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken
            },
            body: JSON.stringify({ latitude, longitude })
        })
            .then(response => response.json())
            .then(data => {
                if (data.closest_place) {
		    document.getElementById('status').textContent += data.closest_place;
                } else {
                    console.error('Location not found');
                }
            })
            .catch((err) => {
                console.error('Error fetching country:', err);
            });
    }
    
    function getFlagEmoji(countryCode) {
	// Convert the country code to uppercase (in case it isn't)
	const codePoints = countryCode.toUpperCase()
        // Split the country code into two characters and convert them to the corresponding regional indicator symbols
              .split('')
              .map(char => 127397 + char.charCodeAt());
	
	// Convert the code points into the flag emoji
	return String.fromCodePoint(...codePoints);
    }

    function error(err) {
        console.warn(`ERROR(${err.code}): ${err.message}`);
        // Handle error or use default coordinates
    }
});

document.getElementById("commandInput").addEventListener("keydown", function(event) {
    if (event.key === "Enter") {
	let input = event.target.value;
	processCommand(input);
	event.target.value = "";  // Clear input after pressing enter
    }
});

function processCommand(input) {
    const outputDiv = document.getElementById("output");

    // Split input into parts to extract command and options
    let parts = input.split(' ');
    let command = parts[0];  // First part is always the main command
    let url = `/${command}`;  // Start building the URL with the command

    // Initialize variables for subcommand and query parameters
    let subcommand = '';
    let queryParams = [];

    // Process the remaining parts (subcommands, flags, and arguments)
    for (let i = 1; i < parts.length; i++) {
	let arg = parts[i];

	if (arg.startsWith('--')) {
	    // Handle double dash arguments (e.g., --program=scan or --all)
	    let [key, value] = arg.substring(2).split('=');
	    if (value) {
		queryParams.push(`${key}=${value}`);  // Add key=value to query parameters
	    } else {
		queryParams.push(key);  // Add key if no value provided (e.g., --all)
	    }
	} else if (arg.startsWith('-')) {
	    // Handle single dash arguments (e.g., -program scan)
	    let key = arg.substring(1);
	    let value = parts[i + 1] && !parts[i + 1].startsWith('-') ? parts[i + 1] : null;
	    if (value) {
		queryParams.push(`${key}=${value}`);  // Add key=value to query parameters
		i++;  // Skip the next part since it's already consumed as a value
	    } else {
		queryParams.push(key);  // Add key if no value provided
	    }
	} else {
	    // If it's not a flag, treat it as a subcommand or a path argument
	    if (!subcommand) {
		subcommand = arg;  // Treat the first non-flag argument as the subcommand
		url += `/${subcommand}`;  // Append to the URL
	    } else {
		// Additional arguments (like `scan` in `deck run scan`) go to the path
		url += `/${arg}`;
	    }
	}
    }

    // If there are query parameters, append them to the URL
    if (queryParams.length > 0) {
	url += `?${queryParams.join('&')}`;
    }

    // GET request with an explicit Accept header
    fetch(url, {
	headers: {
	    'Accept': 'application/json',  // Explicitly tell the server we expect JSON
	}
    })
	.then(response => {
	    if (!response.ok) {  // Check for non-2xx HTTP status codes
		throw new Error(`invalid command`);
	    }
	    return response.text();
	})
	.then(data => {
	    outputDiv.innerHTML += `% ${input}<br>${data}<br>`;  // Show output in terminal
	    outputDiv.scrollTop = outputDiv.scrollHeight;  // Auto-scroll to bottom
	})
	.catch(error => {
	    outputDiv.innerHTML += `% ${input}<br>{"error", "${error.message}"}<br><br>`;
	    outputDiv.scrollTop = outputDiv.scrollHeight;
	});
}
