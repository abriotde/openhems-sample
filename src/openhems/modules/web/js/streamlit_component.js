// Programming of one device: choose how it should run, then send it to Python.
// The programming is sent as a trigger ("program"): it is delivered once, and not sent
// again on each rerun (that would reset the remaining kWh or time).
export default function({ parentElement, setTriggerValue, data}) {
    const container = parentElement.querySelector("#data-container");
    const node = data.node;
    const t = data.translate;
    const img = data.img;
    const modes = node.modes || ["duration"];
    const isProgrammed = node.duration > 0;
    const currentMode = isProgrammed ? node.mode : modes[0];
    const is = (mode) => isProgrammed && currentMode == mode;

    const toTime = (seconds) => {
        const minutes = Math.floor(seconds/60);
        return String(Math.floor(minutes/60)).padStart(2,'0')+":"+String(minutes%60).padStart(2,'0');
    };
    const toSeconds = (value) => {
        if (!value) return 0;
        const vals = value.split(":");
        return (parseInt(vals[0])*60 + parseInt(vals[1]))*60;
    };
    let status = "";
    if (is("duration")) status = `${t.remaining} ${toTime(node.duration)}`;
    else if (is("energy")) status = `${t.remaining} ${node.energy} kWh`;
    else if (is("cycle")) status = t.cycle_running;
    else if (is("cheapest")) status = t.cheapest_running;

    const duration = (is("duration") || is("cycle")) ? node.duration : 7200;
    const energy = is("energy") ? node.energy : 5;
    const idleDelay = is("cycle") ? Math.round(node.idle_delay/60) : 10;
    // The threshold of the running cycle, else the one configured for the device.
    const idlePower = node.idle_power;
    const timeout = (isProgrammed && node.timeout != "0") ? node.timeout : "";
    const options = modes.map((mode) =>
        `<option value="${mode}" ${mode == currentMode ? "selected" : ""}>${t["mode_"+mode]}</option>`
    ).join("");

    container.innerHTML = `<div class="row device">
        <div class="col-25"><label><span class="name"></span>
            <input type="checkbox" class="enabled" ${isProgrammed ? "checked" : ""}></label>
            <div class="status">${status}</div>
        </div>
        <div class="col-75"><div class="conf" ${isProgrammed ? "" : "hidden"}>
            <label class="field">${t.mode} <select class="mode">${options}</select></label>
            <label class="field" data-modes="duration">${img.hourglass} ${t.for}
                <input type="time" class="duration" value="${toTime(duration)}"></label>
            <label class="field" data-modes="energy">${t.energy}
                <input type="number" class="energy" min="0.1" step="any" value="${energy}"> kWh</label>
            <label class="field" data-modes="cycle">${img.hourglass} ${t.estimated}
                <input type="time" class="estimated" value="${toTime(duration)}"></label>
            <label class="field" data-modes="cycle">${t.stop_after}
                <input type="number" class="idle-delay" min="1" step="1" value="${idleDelay}"> min
                ${t.under} <input type="number" class="idle-power" min="0" step="1" value="${idlePower}"> W</label>
            <p class="hint" data-modes="cycle">${t.hint_cycle}</p>
            <p class="hint" data-modes="cheapest">${t.hint_cheapest}</p>
            <label class="field">${img.alarm}
                <span data-modes="duration energy cycle">${t.before}</span>
                <span data-modes="cheapest">${t.until}</span>
                <input type="time" class="timeout" value="${timeout}">
                <span class="hint">${t.optional}</span></label>
            <div class="actions">
                <button type="button" class="apply">${isProgrammed ? t.update : t.apply}</button>
                <span class="error" role="alert"></span>
            </div>
        </div></div></div>`;

    const $ = (selector) => container.querySelector(selector);
    $(".name").textContent = node.name;
    const select = $(".mode");
    const showMode = () => {
        container.querySelectorAll("[data-modes]").forEach((element) => {
            element.hidden = !element.dataset.modes.split(" ").includes(select.value);
        });
        $(".error").textContent = "";
    };
    select.onchange = showMode;
    showMode();

    $(".enabled").onclick = (event) => {
        const checked = event.currentTarget.checked;
        $(".conf").hidden = !checked;
        if (!checked && isProgrammed) { // Cancel the programming
            setTriggerValue("program", {mode: "duration", duration: 0, timeout: ""});
        }
    };
    $(".apply").onclick = () => {
        const mode = select.value;
        const program = {mode: mode, timeout: $(".timeout").value};
        let error = "";
        if (mode == "duration") {
            program.duration = toSeconds($(".duration").value);
            if (!program.duration) error = t.error_duration;
        } else if (mode == "energy") {
            program.energy = parseFloat($(".energy").value);
            if (!(program.energy > 0)) error = t.error_energy;
        } else if (mode == "cycle") {
            program.duration = toSeconds($(".estimated").value);
            program.idle_delay = parseInt($(".idle-delay").value)*60;
            program.idle_power = parseInt($(".idle-power").value);
            if (!program.duration) error = t.error_duration;
            else if (!(program.idle_delay > 0) || !(program.idle_power >= 0)) error = t.error_idle;
        }
        $(".error").textContent = error;
        if (!error) setTriggerValue("program", program);
    };
}
