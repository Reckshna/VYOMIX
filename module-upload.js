(function () {
    const schemas = {
        mosfet: [
            "IGSS_uA_0h", "IGSS_uA_24h",
            "IDSS_uA_0h", "IDSS_uA_24h",
            "VGSth_V_0h", "VGSth_V_24h",
            "RDSon_mOhm_0h", "RDSon_mOhm_24h"
        ],
        resistor: [
            "Resistance_Ohm_0h", "Resistance_Ohm_24h",
            "Voltage_V_0h", "Voltage_V_24h",
            "Current_A_0h", "Current_A_24h",
            "Power_W_0h", "Power_W_24h"
        ],
        diode: [
            "ForwardVoltage_V_0h", "ForwardVoltage_V_24h",
            "ForwardCurrent_mA_0h", "ForwardCurrent_mA_24h",
            "ReverseLeakage_uA_0h", "ReverseLeakage_uA_24h",
            "ReverseVoltage_V_0h", "ReverseVoltage_V_24h"
        ],
        capacitor: [
            "Capacitance_uF_0h", "Capacitance_uF_24h",
            "ESR_Ohm_0h", "ESR_Ohm_24h",
            "LeakageCurrent_uA_0h", "LeakageCurrent_uA_24h",
            "Voltage_V_0h", "Voltage_V_24h"
        ]
    };
    const columnAliases = {
        VGSth_V_0h: ["VGS_th_V_0h"],
        VGSth_V_24h: ["VGS_th_V_24h"],
        RDSon_mOhm_0h: ["RDS_on_mOhm_0h"],
        RDSon_mOhm_24h: ["RDS_on_mOhm_24h"],
        Voltage_V_0h: ["Voltage_V_Resistor_0h", "Voltage_V_Capacitor_0h"],
        Voltage_V_24h: ["Voltage_V_Resistor_24h", "Voltage_V_Capacitor_24h"],
        ForwardVoltage_V_0h: ["Forward_Voltage_V_0h"],
        ForwardVoltage_V_24h: ["Forward_Voltage_V_24h"],
        ForwardCurrent_mA_0h: ["Forward_Current_A_0h"],
        ForwardCurrent_mA_24h: ["Forward_Current_A_24h"],
        ReverseLeakage_uA_0h: ["Reverse_Leakage_Current_uA_0h"],
        ReverseLeakage_uA_24h: ["Reverse_Leakage_Current_uA_24h"],
        ReverseVoltage_V_0h: ["Reverse_Voltage_V_0h"],
        ReverseVoltage_V_24h: ["Reverse_Voltage_V_24h"],
        LeakageCurrent_uA_0h: ["Leakage_Current_mA_0h"],
        LeakageCurrent_uA_24h: ["Leakage_Current_mA_24h"]
    };
    const aliasMultipliers = {
        forward_current_a_0h: 1000,
        forward_current_a_24h: 1000,
        leakage_current_ma_0h: 1000,
        leakage_current_ma_24h: 1000
    };

    function parseCSV(text) {
        const rows = [];
        let row = [];
        let value = "";
        let quoted = false;

        for (let index = 0; index < text.length; index++) {
            const character = text[index];
            if (character === '"') {
                if (quoted && text[index + 1] === '"') {
                    value += '"';
                    index++;
                } else {
                    quoted = !quoted;
                }
            } else if (!quoted && character === ",") {
                row.push(value.trim());
                value = "";
            } else if (!quoted && (character === "\n" || character === "\r")) {
                if (character === "\r" && text[index + 1] === "\n") index++;
                row.push(value.trim());
                if (row.some(cell => cell !== "")) rows.push(row);
                row = [];
                value = "";
            } else {
                value += character;
            }
        }

        if (quoted) throw new Error("CSV contains an unclosed quoted value.");
        row.push(value.trim());
        if (row.some(cell => cell !== "")) rows.push(row);
        return rows;
    }

    function normalizeType(value) {
        const type = String(value || "").trim().toLowerCase();
        if (type.includes("mos")) return "mosfet";
        if (type.includes("res")) return "resistor";
        if (type.includes("diode")) return "diode";
        if (type.includes("capac")) return "capacitor";
        return type;
    }

    function findColumn(headers, names) {
        return names
            .map(name => headers.findIndex(header => header.toLowerCase() === name.toLowerCase()))
            .find(index => index !== -1) ?? -1;
    }

    function csvValue(value) {
        const text = String(value ?? "");
        return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    }

    function configure(options) {
        const cards = [...document.querySelectorAll(".mode-card")];
        const singleFields = document.getElementById("singleComponentFields");
        const circuitFields = document.getElementById("circuitFields");
        const componentType = document.getElementById("componentType");
        const componentId = document.getElementById("componentId");
        const componentIdLabel = document.querySelector('label[for="componentId"]');
        const circuitId = document.getElementById("circuitId");
        const lotId = document.getElementById("lotId");
        const uploadHeading = document.getElementById("uploadHeading");
        const uploadDescription = document.getElementById("uploadDescription");
        const dropHeading = document.getElementById("dropHeading");
        const dropDescription = document.getElementById("dropDescription");
        const submitButton = document.getElementById(options.buttonId);
        const fileInput = document.getElementById("csvFile");
        const fileName = document.getElementById("fileName");
        const fileSize = document.getElementById("fileSize");
        const componentCount = document.getElementById("componentCount");
        const fileInformation = document.getElementById("fileInformation");
        const selectedFile = document.getElementById("selectedFile");
        const message = document.getElementById("uploadMessage");
        const validationStatus = document.getElementById("validationStatus");
        let mode = "single";
        let sourceFile = null;
        let latestResult = null;

        function setMessage(text, type) {
            message.textContent = text;
            message.className = `upload-message ${type || ""}`.trim();
        }

        function updateMode(nextMode) {
            mode = nextMode;
            cards.forEach(card => {
                const active = card.dataset.mode === mode;
                card.classList.toggle("active", active);
                card.setAttribute("aria-pressed", String(active));
            });

            singleFields.hidden = mode !== "single" && mode !== "lot";
            circuitFields.hidden = mode !== "circuit";
            if (componentIdLabel) componentIdLabel.hidden = mode !== "single";
            componentId.hidden = mode !== "single";
            componentId.required = mode === "single";
            circuitId.required = mode === "circuit";
            lotId.required = false;
            const typeLabel = componentType.options[componentType.selectedIndex].text;
            uploadHeading.textContent = mode === "single"
                ? `Upload ${typeLabel} Data`
                : mode === "lot" ? `Upload ${typeLabel} Lot Data` : "Upload Circuit Data";
            uploadDescription.textContent = mode === "single"
                ? `Upload one ${typeLabel.toLowerCase()}'s measurement data as a CSV.`
                : mode === "lot"
                    ? `Upload the lot CSV to screen each ${typeLabel.toLowerCase()} independently.`
                    : "Upload one CSV containing the circuit's component measurements.";
            dropHeading.textContent = mode === "single"
                ? `Upload Single ${typeLabel} CSV`
                : mode === "lot" ? `Upload ${typeLabel} Lot CSV` : "Upload Circuit CSV";
            dropDescription.textContent = mode === "single"
                ? `Drag & drop the ${typeLabel.toLowerCase()} CSV file here`
                : mode === "lot"
                    ? `Drag & drop the ${typeLabel.toLowerCase()} lot CSV file here`
                    : "Drag & drop the circuit CSV file here";
            submitButton.textContent = mode === "single"
                ? options.singleButton
                : mode === "lot" ? options.lotButton : options.circuitButton;

            if (sourceFile) options.onContextChange();
        }

        cards.forEach(card => card.addEventListener("click", () => updateMode(card.dataset.mode)));
        componentType.addEventListener("change", () => {
            updateMode(mode);
            if (sourceFile) options.onContextChange();
        });
        [componentId, circuitId, lotId].forEach(input => {
            input.addEventListener("input", () => {
                if (sourceFile) options.onContextChange();
            });
        });
        updateMode(mode);

        async function prepare(file) {
            sourceFile = file;
            if (!file || !file.name.toLowerCase().endsWith(".csv")) {
                throw new Error("Please select a CSV file.");
            }

            const parsed = parseCSV((await file.text()).replace(/^\uFEFF/, ""));
            if (parsed.length < 2) throw new Error("No component records were found.");

            const headers = parsed[0].map(header => header.trim());
            const rows = parsed.slice(1);
            const idIndex = findColumn(headers, ["component_id", "part_id", "id"]);
            const typeIndex = findColumn(headers, ["component_type", "type"]);
            const lotIndex = findColumn(headers, ["lot_id", "lot", "batch_id", "batch"]);
            const issues = [];

            if (mode === "single" && rows.length !== 1) {
                issues.push("Single Component mode requires exactly one data row.");
            }
            if (mode === "circuit" && idIndex === -1) {
                issues.push("Circuit CSV requires a component_id, part_id, or id column.");
            }
            if (mode === "circuit" && typeIndex === -1) {
                issues.push("Circuit CSV requires a component_type or type column.");
            }
            if (mode === "lot" && idIndex === -1) {
                issues.push("Lot CSV requires a component_id, part_id, or id column.");
            }
            if (mode === "lot" && !lotId.value.trim() &&
                (lotIndex === -1 || rows.some(row => !String(row[lotIndex] || "").trim()))) {
                issues.push("Enter a Lot / Batch ID or include Lot_ID for every row.");
            }
            if (mode === "single" && !componentId.value.trim()) {
                issues.push("Enter a Component ID.");
            }
            if (mode === "circuit" && !circuitId.value.trim()) {
                issues.push("Enter a Circuit ID.");
            }

            const types = rows.map(row => mode === "single"
                ? componentType.value.toLowerCase()
                : mode === "lot"
                    ? componentType.value.toLowerCase()
                    : normalizeType(row[typeIndex] || ""));
            const ids = [];
            let missingValues = 0;
            let invalidValues = 0;
            const unsupportedTypes = [];

            rows.forEach((row, rowIndex) => {
                const type = types[rowIndex];
                const id = mode === "single"
                    ? componentId.value.trim()
                    : (mode === "lot" || mode === "circuit")
                        ? String(row[idIndex] || "").trim()
                        : "";
                if (mode === "lot" && typeIndex !== -1) {
                    const rowType = normalizeType(row[typeIndex] || "");
                    if (rowType && rowType !== type) {
                        unsupportedTypes.push(`${rowType} (selected lot type is ${type})`);
                    }
                }
                if (mode === "circuit" || mode === "lot") {
                    if (!id) missingValues++;
                    else ids.push(id);
                }
                if (!schemas[type]) {
                    unsupportedTypes.push(type || "blank");
                    return;
                }

                schemas[type].forEach(column => {
                    const candidateIndexes = [column, ...(columnAliases[column] || [])]
                        .map(name => findColumn(headers, [name]))
                        .filter(index => index !== -1);
                    const columnIndex = candidateIndexes.find(index => String(row[index] || "").trim()) ??
                        candidateIndexes[0] ?? -1;
                    const value = columnIndex === -1 ? "" : row[columnIndex] || "";
                    if (!value.trim()) missingValues++;
                    else if (!Number.isFinite(Number(value))) invalidValues++;
                });
            });

            const duplicateIds = [...new Set(ids.filter((id, index) => ids.indexOf(id) !== index))];
            if (duplicateIds.length) issues.push(`Duplicate component IDs: ${duplicateIds.join(", ")}.`);
            if (unsupportedTypes.length) issues.push(`Unsupported component types: ${[...new Set(unsupportedTypes)].join(", ")}.`);
            if (missingValues) issues.push(`Missing required measurement values: ${missingValues}.`);
            if (invalidValues) issues.push(`Invalid numeric values: ${invalidValues}.`);

            if (issues.length) {
                latestResult = { valid: false, count: rows.length, issues, types };
                if (validationStatus) validationStatus.textContent = "Invalid";
                submitButton.disabled = true;
                setMessage(issues.join(" "), "error");
                options.onValidation(latestResult);
                throw new Error(issues.join(" "));
            }

            const normalizedHeaders = [...headers];
            const normalizedRows = rows.map(row => [...row]);
            Object.entries(columnAliases).forEach(([canonical, aliases]) => {
                let targetIndex = findColumn(normalizedHeaders, [canonical]);
                const sourceIndexes = [canonical, ...aliases]
                    .map(alias => findColumn(normalizedHeaders, [alias]))
                    .filter(index => index !== -1);
                if (!sourceIndexes.length) return;
                if (targetIndex === -1) {
                    targetIndex = normalizedHeaders.length;
                    normalizedHeaders.push(canonical);
                    normalizedRows.forEach(row => row.push(""));
                }
                normalizedRows.forEach(row => {
                    const sourceIndex = sourceIndexes.find(index => String(row[index] || "").trim()) ??
                        sourceIndexes[0];
                    const multiplier = aliasMultipliers[normalizedHeaders[sourceIndex].toLowerCase()] || 1;
                    const value = row[sourceIndex] || "";
                    row[targetIndex] = value && multiplier !== 1
                        ? String(Number(value) * multiplier)
                        : value;
                });
            });
            const ensureColumn = (names, canonical) => {
                let index = findColumn(normalizedHeaders, names);
                if (index === -1) {
                    normalizedHeaders.push(canonical);
                    normalizedRows.forEach(values => values.push(""));
                    index = normalizedHeaders.length - 1;
                }
                return index;
            };
            const normalizedIdIndex = ensureColumn(["component_id", "part_id", "id"], "component_id");
            const normalizedTypeIndex = ensureColumn(["component_type", "type"], "component_type");
            const normalizedLotIndex = ensureColumn(["lot_id", "lot", "batch_id", "batch"], "lot_id");

            normalizedRows.forEach((row, index) => {
                if (mode === "single") row[normalizedIdIndex] = componentId.value.trim();
                row[normalizedTypeIndex] = types[index];
                if (mode === "single" || !String(row[normalizedLotIndex] || "").trim()) {
                    row[normalizedLotIndex] = lotId.value.trim();
                }
            });

            const normalizedCSV = [normalizedHeaders, ...normalizedRows]
                .map(row => row.map(csvValue).join(","))
                .join("\r\n");
            const normalizedFile = new File([normalizedCSV], file.name, { type: "text/csv" });
            latestResult = { valid: true, count: rows.length, issues: [], types };
            if (validationStatus) validationStatus.textContent = "Valid";
            submitButton.disabled = false;
            setMessage(
                mode === "single"
                    ? `${types[0].toUpperCase()} CSV is valid. One component is ready for ${options.actionLabel.toLowerCase()}.`
                    : mode === "lot"
                        ? `Lot CSV is valid. ${rows.length} ${types[0]} items are ready for individual screening.`
                        : `Circuit CSV is valid. ${rows.length} components are ready for ${options.actionLabel.toLowerCase()}.`,
                "success"
            );
            options.onValidation(latestResult);
            return normalizedFile;
        }

        function displayFile(file) {
            selectedFile.textContent = `Selected: ${file.name}`;
            fileName.textContent = file.name;
            fileSize.textContent = options.formatSize(file.size);
            fileInformation.style.display = "grid";
        }

        function clear() {
            sourceFile = null;
            latestResult = null;
            submitButton.disabled = true;
            if (fileInput) fileInput.value = "";
            selectedFile.textContent = "No file selected";
            fileInformation.style.display = "none";
            componentCount.textContent = "0";
            if (validationStatus) validationStatus.textContent = "Waiting";
            setMessage("", "");
        }

        return {
            prepare,
            displayFile,
            getSourceFile: () => sourceFile,
            getMode: () => mode,
            getResult: () => latestResult,
            clear,
            setMessage
        };
    }

    window.VyomixModuleUpload = { configure };
})();
