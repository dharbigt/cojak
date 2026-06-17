function calculateRadicalSliderSize() {
  // Calculate how many 3rem tiles can fit in the viewport width
  // Account for padding, nav buttons, and gaps
  const viewportWidth = window.innerWidth;
  const availableWidth = viewportWidth - 140; // nav buttons + padding + gaps
  const tileSize = 3 * 16; // 3rem in pixels (assuming 16px = 1rem)
  let sliderSize = Math.floor(availableWidth / tileSize);
  
  // Ensure odd number for center glyph
  if (sliderSize % 2 === 0) {
    sliderSize--;
  }
  
  // Minimum of 5, maximum reasonable size
  return Math.max(5, Math.min(sliderSize, 21));
}

let RADICAL_SLIDER_SIZE = calculateRadicalSliderSize();

function initRadicalSlider() {
  // Recalculate slider size on init
  RADICAL_SLIDER_SIZE = calculateRadicalSliderSize();
  
  const slider = document.querySelector(".zi-slider");
  if (!slider) return;

  const track = slider.querySelector(".zi-track");
  const prevBtn = slider.querySelector("#prev-radical");
  const nextBtn = slider.querySelector("#next-radical");

  const currentRadicalId = parseInt(
    window.location.pathname.split("/").pop() || "",
    10
  );

  let allRadicals = [];
  let currentIndex = 0;

  const renderRadicals = (radicals, activeIndex = 0) => {
    track.innerHTML = "";

    if (!radicals.length) {
      const empty = document.createElement("li");
      empty.textContent = "No radicals";
      track.appendChild(empty);
      return;
    }

    // Calculate the window of radicals to show
    const halfSize = Math.floor(RADICAL_SLIDER_SIZE / 2);
    let startIdx = activeIndex - halfSize;
    let endIdx = activeIndex + halfSize + 1;

    // Handle boundaries
    if (startIdx < 0) {
      endIdx -= startIdx;
      startIdx = 0;
    }
    if (endIdx > radicals.length) {
      startIdx = Math.max(0, radicals.length - RADICAL_SLIDER_SIZE);
      endIdx = radicals.length;
    }

    const visibleRadicals = radicals.slice(startIdx, endIdx);
    const centerIndex = Math.min(halfSize, activeIndex - startIdx);

        visibleRadicals.forEach((radical, idx) => {
      const li = document.createElement("li");
      li.className = "zi-track-item";
      if (idx === centerIndex) {
        li.classList.add("active");
      }
      li.dataset.radicalId = radical.kRadicalID;
      li.style.cursor = "pointer";
      
      // Create a wrapper to hold pinyin and hanzi
      li.style.position = "relative";
      li.style.display = "flex";
      li.style.flexDirection = "column";
      li.style.alignItems = "center";
      li.style.justifyContent = "center";
      
      // Add mandarin label if available
      if (radical.mandarin) {
        const pinyinLabel = document.createElement("div");
        pinyinLabel.style.fontSize = "6px";
        pinyinLabel.style.color = "var(--cool-gray, #999)";
        pinyinLabel.style.fontFamily = "var(--font-sans, sans-serif)";
        pinyinLabel.style.whiteSpace = "nowrap";
        pinyinLabel.style.lineHeight = "1";
        pinyinLabel.style.marginBottom = "2px";
        pinyinLabel.textContent = radical.mandarin;
        li.appendChild(pinyinLabel);
      }
      
      li.appendChild(document.createTextNode(radical.hanzi));
      
      // Add click handler to navigate to this radical
      li.addEventListener("click", () => {
        window.location.href = `/index/${radical.kRadicalID}`;
      });
      
      track.appendChild(li);
    });

    currentIndex = activeIndex;
  };

  const loadRadicals = async () => {
    try {
      const response = await fetch("/unihan/radicals");
      if (!response.ok) {
        throw new Error(`Request failed with ${response.status}`);
      }
      const data = await response.json();
      allRadicals = data.radicals || [];
      
      // Find the current radical's index
      const initialIndex = allRadicals.findIndex(
        (r) => r.kRadicalID === currentRadicalId
      );
      
      renderRadicals(allRadicals, Math.max(0, initialIndex));
    } catch (error) {
      console.error("Failed to load radicals:", error);
      const li = document.createElement("li");
      li.textContent = "Error loading radicals";
      track.appendChild(li);
    }
  };

  const scrollToRadical = (direction) => {
    if (!allRadicals.length) return;

    let newIndex = currentIndex;
    if (direction === "next") {
      newIndex = Math.min(currentIndex + 1, allRadicals.length - 1);
    } else {
      newIndex = Math.max(currentIndex - 1, 0);
    }

    const newRadical = allRadicals[newIndex];
    if (newRadical) {
      // Navigate to the new radical's page
      window.location.href = `/index/${newRadical.kRadicalID}`;
    }
  };

  prevBtn?.addEventListener("click", () => {
    scrollToRadical("prev");
  });

  nextBtn?.addEventListener("click", () => {
    scrollToRadical("next");
  });

  // Load radicals on page load
  loadRadicals();
}

document.addEventListener("DOMContentLoaded", initRadicalSlider);
