function calculateSliderSize() {
  // Calculate how many 3rem tiles can fit in the viewport width
  // Account for padding (10px each side = 20px total), nav buttons (~50px each = 100px), and gaps (0.5rem each side = 16px)
  const viewportWidth = window.innerWidth;
  const availableWidth = viewportWidth; // nav buttons + padding + gaps
  const tileSize = 2 * 16; // 3rem in pixels (assuming 16px = 1rem)
  let sliderSize = Math.floor(availableWidth / tileSize);
  
  // Ensure odd number for center glyph
  if (sliderSize % 2 === 0) {
    sliderSize--;
  }
  
  // Minimum of 5, maximum reasonable size
  return Math.max(5, Math.min(sliderSize, 21));
}

let SLIDER_SIZE = calculateSliderSize();

function initUnihanSlider() {
  // Recalculate slider size on init
  SLIDER_SIZE = calculateSliderSize();
  
  const slider = document.getElementById("unihanSlider");
  if (!slider) return;

  const track = slider.querySelector(".unihan-track");
  const status = slider.querySelector("[data-role='status']");
  const prevBtn = slider.querySelector("[data-direction='prev']");
  const nextBtn = slider.querySelector("[data-direction='next']");
  const detailFields = {};
  document.querySelectorAll("[data-detail]").forEach((el) => {
    detailFields[el.dataset.detail] = el;
  });

  const initialRowId = parseInt(
    document.body?.dataset?.initialRow || "",
    10
  );

  let state = {
    start: 0,
    size: SLIDER_SIZE,
    total: 0,
    next_start: 0,
    prev_start: 0,
  };
  let detailRequestToken = 0;

  const setDetailText = (radical, strokesWithout, strokesWith, readings = {}) => {
    const fallback = "—";
    if (detailFields.radical) {
      // Clear any existing content
      detailFields.radical.innerHTML = "";
      
      if (radical && radical !== fallback && radical !== "Loading…" && radical !== "Unavailable") {
        // Extract radical number from the label (e.g., "⺌ (Radical 2)" -> "2")
        const radicalMatch = radical.match(/Radical (\d+)/);
        if (radicalMatch) {
          const radicalNum = radicalMatch[1];
          const radicalChar = radical.match(/^(.)/)[1]; // Get the first character (the radical glyph)
          const link = document.createElement("a");
          link.href = `/index/${radicalNum}`;
          link.textContent = radicalChar;
          link.style.textDecoration = "none";
          detailFields.radical.appendChild(link);
          
          // Add the "(Radical XYZ)" text after the link
          const textNode = document.createTextNode(` (Radical ${radicalNum})`);
          detailFields.radical.appendChild(textNode);
        } else {
          detailFields.radical.textContent = radical;
        }
      } else {
        detailFields.radical.textContent = radical || fallback;
      }
    }
    if (detailFields.definition) {
      detailFields.definition.textContent = readings.definition || fallback;
    }
    if (detailFields["strokes-without"]) {
      detailFields["strokes-without"].textContent =
        strokesWithout != null ? strokesWithout : fallback;
    }
    if (detailFields["strokes-with"]) {
      detailFields["strokes-with"].textContent =
        strokesWith != null ? strokesWith : fallback;
    }
        const mapping = {
      mandarin: readings.mandarin,
      cantonese: readings.cantonese,
      "japanese-on": readings.japaneseOn,
      "japanese-kun": readings.japaneseKun,
      korean: readings.korean,
      vietnamese: readings.vietnamese,
    };
    Object.entries(mapping).forEach(([key, value]) => {
      const el = detailFields[key];
      if (el) {
        if (key === "mandarin" && value && value !== fallback) {
          // For mandarin, create separate links for each syllable
          // Split on spaces and filter out empty strings
          const syllables = value.split(/\s+/).filter(s => s.length > 0);
          el.innerHTML = "";
          syllables.forEach((syllable, index) => {
            // Use syllable with tones in the URL to honor the specific tone
            const link = document.createElement("a");
            link.href = `/search/chinese/${encodeURIComponent(syllable)}`;
            link.textContent = syllable;
            link.style.textDecoration = "none";
            link.style.color = "var(--liddell)";
            el.appendChild(link);
            // Add space between syllables (except after last one)
            if (index < syllables.length - 1) {
              el.appendChild(document.createTextNode(" "));
            }
          });
        } else if ((key === "japanese-on" || key === "japanese-kun" || key === "korean") && value && value !== fallback) {
          // For Japanese readings, use the HTML version with both hiragana and romaji links styled like pinyin
          el.innerHTML = value;
          // Post-process: ensure all <a> inside have the correct style
          Array.from(el.querySelectorAll('a')).forEach(a => {
            a.style.textDecoration = "none";
            a.style.color = "var(--liddell)";
          });
        } else {
          el.textContent = value || fallback;
        }
      }
    });
  };

  const setDetailLoading = () => {
    setDetailText("Loading…", null, null, {
      definition: "",
      mandarin: "",
      cantonese: "",
      japaneseOn: "",
      japaneseKun: "",
      korean: "",
      vietnamese: "",
    });
  };

  const loadDetail = (rowId) => {
    if (!rowId) {
      setDetailText(null, null, null);
      return;
    }

    detailRequestToken += 1;
    const currentToken = detailRequestToken;
    setDetailLoading();

    fetch(`/unihan/detail/${rowId}`)
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Detail request failed: ${response.status}`);
        }
        return response.json();
      })
      .then((data) => {
        if (currentToken !== detailRequestToken) return;
        
        // Update the URL to reflect the current Unicode codepoint
        if (data.unicode) {
          const newUrl = `/zi/${data.unicode}`;
          window.history.replaceState({ rowId }, "", newUrl);
          
          // Update the page title and subtitle
          const subtitle = document.getElementById('cojak-subtitle');
          if (subtitle) {
            subtitle.textContent = `Unicode/Hanzi Search: ${data.unicode} (${data.hanzi})`;
          }
          document.title = `Unicode/Hanzi: ${data.unicode} (${data.hanzi})`;
          
          // Update the large character display
          const charDisplay = document.getElementById('unihanCharDisplay');
          if (charDisplay) {
            charDisplay.textContent = data.hanzi || '—';
          }
          
          // Load CEDICT entries for this character
          loadCedictEntries(data.unicode);
        }
        
        const radicalLabel = data.radical_char
          ? `${data.radical_char} (Radical ${data.radical_number || "?"})`
          : data.radical_number
          ? `Radical ${data.radical_number}`
          : "—";
        setDetailText(
          radicalLabel,
          data.strokes_without_radical,
          data.strokes_with_radical,
          {
            definition: data.definition,
            mandarin: data.mandarin,
            cantonese: data.cantonese,
            japaneseOn: data.japanese_on_html || data.japanese_on,
            japaneseKun: data.japanese_kun_html || data.japanese_kun,
            korean: data.korean_html || data.korean,
            vietnamese: data.vietnamese,
          }
        );
      })
      .catch((error) => {
        console.error(error);
        if (currentToken !== detailRequestToken) return;
        setDetailText("Unavailable", null, null);
        clearCedictEntries();
      });
  };

  const loadCedictEntries = (unicode) => {
    fetch(`/cedict/entries/${unicode}`)
      .then((response) => {
        if (!response.ok) throw new Error("CEDICT request failed");
        return response.json();
      })
      .then((data) => {
        renderCedictEntries(data.primary, data.secondary);
      })
      .catch((error) => {
        console.error("Failed to load CEDICT entries:", error);
        clearCedictEntries();
      });
  };

  const convertPinyinToneNumbersToMarks = (pinyinStr) => {
    if (!pinyinStr) return "";
    
    const toneMarks = {
      'a': ['a', 'ā', 'á', 'ǎ', 'à'],
      'e': ['e', 'ē', 'é', 'ě', 'è'],
      'i': ['i', 'ī', 'í', 'ǐ', 'ì'],
      'o': ['o', 'ō', 'ó', 'ǒ', 'ò'],
      'u': ['u', 'ū', 'ú', 'ǔ', 'ù'],
      'ü': ['ü', 'ǖ', 'ǘ', 'ǚ', 'ǜ'],
      'v': ['v', 'ǖ', 'ǘ', 'ǚ', 'ǜ'],
    };
    
    const syllables = pinyinStr.trim().split(/\s+/);
    return syllables.map(syllable => {
      syllable = syllable.toLowerCase();
      if (!syllable) return "";
      
      let toneNum = 0;
      if (syllable && /\d$/.test(syllable)) {
        toneNum = parseInt(syllable[syllable.length - 1]);
        syllable = syllable.slice(0, -1);
      }
      
      if ('a' in toneMarks && syllable.includes('a')) {
        return syllable.replace('a', toneMarks['a'][toneNum]);
      } else if ('e' in toneMarks && syllable.includes('e')) {
        return syllable.replace('e', toneMarks['e'][toneNum]);
      } else if (syllable.includes('ou')) {
        return syllable.replace('ou', toneMarks['o'][toneNum] + 'u');
      } else {
        for (let i = syllable.length - 1; i >= 0; i--) {
          if (syllable[i] in toneMarks) {
            return syllable.slice(0, i) + toneMarks[syllable[i]][toneNum] + syllable.slice(i + 1);
          }
        }
      }
      return syllable;
    }).join(' ');
  };

  const formatDefinition = (defStr) => {
    if (!defStr) return [];
    // Split by / and filter out empty strings
    return defStr.split('/').map(s => s.trim()).filter(s => s.length > 0);
  };

  const renderCedictEntries = (primary, secondary) => {
    const primaryDiv = document.getElementById("cedictPrimary");
    const secondaryDiv = document.getElementById("cedictSecondary");
    const emptyMsg = document.getElementById("cedictEmpty");
    
    primaryDiv.innerHTML = "";
    secondaryDiv.innerHTML = "";
    emptyMsg.style.display = "none";
    
    if ((!primary || primary.length === 0) && (!secondary || secondary.length === 0)) {
      emptyMsg.style.display = "block";
      return;
    }
    
    if (primary && primary.length > 0) {
      const heading = document.createElement("h3");
      heading.textContent = "Primary CEDICT Entries";
      primaryDiv.appendChild(heading);
      
      primary.forEach((entry) => {
        const entryDiv = document.createElement("div");
        entryDiv.className = "cedict-entry";
        
        const pinyinConverted = convertPinyinToneNumbersToMarks(entry.cPinyin);
        const headerP = document.createElement("p");
        headerP.className = "cedict-header";
        
        // Create links for each character
        const strongElem = document.createElement("strong");
        for (let i = 0; i < entry.hanzi.length; i++) {
          const char = entry.hanzi.charAt(i);
          const codepoint = char.charCodeAt(0).toString(16).toUpperCase().padStart(4, '0');
          const linkElem = document.createElement("a");
          linkElem.href = `/zi/${codepoint}`;
          linkElem.textContent = char;
          strongElem.appendChild(linkElem);
        }
        headerP.appendChild(strongElem);
        
        // Create links for each pinyin syllable
        const syllables = entry.cPinyin.split(/\s+/);
        const pinyinContainer = document.createTextNode(" (");
        headerP.appendChild(pinyinContainer);
        syllables.forEach((syl, index) => {
          const sylLink = document.createElement("a");
          sylLink.href = `/search/chinese/${encodeURIComponent(syl)}`;
          sylLink.textContent = pinyinConverted.split(/\s+/)[index] || syl;
          headerP.appendChild(sylLink);
          if (index < syllables.length - 1) {
            headerP.appendChild(document.createTextNode(" "));
          }
        });
        headerP.appendChild(document.createTextNode(")"));
        entryDiv.appendChild(headerP);
        
        const definitions = formatDefinition(entry.cDefinition);
        if (definitions.length > 0) {
          const ol = document.createElement("ol");
          definitions.forEach(def => {
            const li = document.createElement("li");
            li.textContent = def;
            ol.appendChild(li);
          });
          entryDiv.appendChild(ol);
        }
        
        primaryDiv.appendChild(entryDiv);
      });
    }
    
    if (secondary && secondary.length > 0) {
      const heading = document.createElement("h3");
      heading.textContent = "Secondary CEDICT Entries";
      secondaryDiv.appendChild(heading);
      
      secondary.forEach((entry) => {
        const entryDiv = document.createElement("div");
        entryDiv.className = "cedict-entry";
        
        const pinyinConverted = convertPinyinToneNumbersToMarks(entry.cPinyin);
        const headerP = document.createElement("p");
        headerP.className = "cedict-header";
        
        // Create links for each character
        const strongElem = document.createElement("strong");
        for (let i = 0; i < entry.hanzi.length; i++) {
          const char = entry.hanzi.charAt(i);
          const codepoint = char.charCodeAt(0).toString(16).toUpperCase().padStart(4, '0');
          const linkElem = document.createElement("a");
          linkElem.href = `/zi/${codepoint}`;
          linkElem.textContent = char;
          strongElem.appendChild(linkElem);
        }
        headerP.appendChild(strongElem);
        
        // Create links for each pinyin syllable
        const syllables = entry.cPinyin.split(/\s+/);
        const pinyinContainer = document.createTextNode(" (");
        headerP.appendChild(pinyinContainer);
        syllables.forEach((syl, index) => {
          const sylLink = document.createElement("a");
          sylLink.href = `/search/chinese/${encodeURIComponent(syl)}`;
          sylLink.textContent = pinyinConverted.split(/\s+/)[index] || syl;
          headerP.appendChild(sylLink);
          if (index < syllables.length - 1) {
            headerP.appendChild(document.createTextNode(" "));
          }
        });
        headerP.appendChild(document.createTextNode(")"));
        entryDiv.appendChild(headerP);
        
        const definitions = formatDefinition(entry.cDefinition);
        if (definitions.length > 0) {
          const ol = document.createElement("ol");
          definitions.forEach(def => {
            const li = document.createElement("li");
            li.textContent = def;
            ol.appendChild(li);
          });
          entryDiv.appendChild(ol);
        }
        
        secondaryDiv.appendChild(entryDiv);
      });
    }
  };

  const clearCedictEntries = () => {
    document.getElementById("cedictPrimary").innerHTML = "";
    document.getElementById("cedictSecondary").innerHTML = "";
    document.getElementById("cedictEmpty").style.display = "block";
  };

  const renderItems = (items = []) => {
    track.innerHTML = "";

    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "unihan-track-item";
      empty.textContent = "No data";
      track.appendChild(empty);
      return;
    }

    const centerIndex = Math.floor(items.length / 2);

    items.forEach((item, idx) => {
      const card = document.createElement("li");
      card.className = "unihan-track-item";
      if (idx === centerIndex) {
        card.classList.add("active");
      }
      card.dataset.rowId = item.id;
      card.style.cursor = "pointer";
      
      // Create a wrapper to hold pinyin and hanzi
      card.style.position = "relative";
      card.style.display = "flex";
      card.style.flexDirection = "column";
      card.style.alignItems = "center";
      card.style.justifyContent = "center";
      
      // Add pinyin label if available
      if (item.mandarin) {
        const pinyinLabel = document.createElement("div");
        pinyinLabel.style.fontSize = "6px";
        pinyinLabel.style.color = "var(--cool-gray, #999)";
        pinyinLabel.style.fontFamily = "var(--font-sans, sans-serif)";
        pinyinLabel.style.whiteSpace = "nowrap";
        pinyinLabel.style.lineHeight = "1";
        pinyinLabel.style.marginBottom = "2px";
        pinyinLabel.textContent = item.mandarin;
        card.appendChild(pinyinLabel);
      }
      
      card.appendChild(document.createTextNode(item.hanzi || "?"));
      
      // Add click handler to navigate to this character
      card.addEventListener("click", async () => {
        try {
          const data = await fetchBatch({ centerRowId: item.id });
          applyData(data);
        } catch (err) {
          console.error("Failed to load character:", err);
        }
      });
      
      track.appendChild(card);
    });
  };

  const fetchBatch = async ({ offset = 0, centerRowId = null } = {}) => {
    let url = `/unihan/batch?size=${SLIDER_SIZE}`;
    if (centerRowId) {
      url += `&center_row_id=${centerRowId}`;
    } else {
      url += `&start=${offset}`;
    }
    const response = await fetch(url);

    if (!response.ok) {
      throw new Error(`Request failed with ${response.status}`);
    }

    return response.json();
  };

  const applyData = (data) => {
    state = data;
    const items = data.items || [];
    renderItems(items);

    const centerItem = items[Math.floor(items.length / 2)];
    if (centerItem) {
      loadDetail(centerItem.id);
    } else {
      setDetailText(null, null, null);
    }
  };

  const animateTrack = (direction) =>
    new Promise((resolve) => {
      const firstCard = track.querySelector(".unihan-track-item");
      const trackStyle = getComputedStyle(track);
      const cardWidth = firstCard?.offsetWidth || 100;
      const gap =
        parseFloat(trackStyle.columnGap || trackStyle.gap || "0") || 0;
      const shift = cardWidth + gap;
      track.style.setProperty("--slide-distance", `${shift}px`);

      requestAnimationFrame(() => {
        const className = direction === "next" ? "slide-right" : "slide-left";
        track.classList.add(className);
        track.addEventListener(
          "transitionend",
          () => {
            track.classList.add("no-transition");
            track.classList.remove("slide-left", "slide-right");
            // Force reflow so transform reset happens without animation.
            // eslint-disable-next-line no-unused-expressions
            track.offsetHeight;
            track.classList.remove("no-transition");
            resolve();
          },
          { once: true }
        );
      });
    });

  const updateSlider = (options = {}) => {
    const {
      offset = 0,
      animate = false,
      direction = "next",
      centerRowId = null,
    } = options;

    if (slider.dataset.animating === "true") {
      return;
    }

    slider.dataset.animating = "true";

    let dataReady = false;
    let animationDone = !animate;
    let pendingData = null;

    const finalize = () => {
      if (!dataReady || !animationDone) {
        return;
      }
      applyData(pendingData);
      slider.dataset.animating = "false";
    };

    fetchBatch({ offset, centerRowId })
      .then((data) => {
        pendingData = data;
        dataReady = true;
        finalize();
      })
      .catch((error) => {
        console.error("Failed to load Unihan batch", error);
        status.textContent = "Unable to load data";
        track.innerHTML = "";
        slider.dataset.animating = "false";
      });

    if (animate) {
      animateTrack(direction).then(() => {
        animationDone = true;
        finalize();
      });
    } else {
      animationDone = true;
      finalize();
    }
  };

  prevBtn?.addEventListener("click", () => {
    if (!state.total) return;
    updateSlider({ offset: state.prev_start, animate: false, direction: "prev" });
  });

  nextBtn?.addEventListener("click", () => {
    if (!state.total) return;
    updateSlider({ offset: state.next_start, animate: false, direction: "next" });
  });

  if (Number.isInteger(initialRowId)) {
    updateSlider({ centerRowId: initialRowId, animate: false });
  } else {
    updateSlider({ offset: 0, animate: false });
  }
}

document.addEventListener("DOMContentLoaded", initUnihanSlider);
