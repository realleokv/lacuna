"""Smoke/E2E sobre Waitress e assets reais. Run via --help for optional environments."""

from collections import Counter
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import tempfile
from urllib.request import build_opener, ProxyHandler
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PACKS = [
    json.loads(p.read_text()) for p in sorted((ROOT / "data/subjects").glob("*.json"))
]
BANK = {
    q["id"]: q
    for a in PACKS
    for t in a["tracks"]
    for l in t["lessons"]
    for q in l["questions"]
}
parser = argparse.ArgumentParser()
parser.add_argument(
    "--browser", choices=["chromium", "firefox", "webkit"], default="chromium"
)
parser.add_argument("--width", type=int, default=390)
parser.add_argument("--height", type=int, default=844)
parser.add_argument(
    "--sweep",
    action="store_true",
    help="Percorre todas as práticas e conclusões de trilha.",
)
parser.add_argument(
    "--audit",
    action="store_true",
    help="Verifica contraste e reflow nas telas do hub e do acervo.",
)
parser.add_argument("--axe", type=Path, help="Caminho para axe.min.js, opcional.")
parser.add_argument(
    "--reopen",
    action="store_true",
    help="Valida reinício real do navegador, preservação do acervo, corrupção e recuperação HTTP.",
)
parser.add_argument("--pulse", action="store_true", help="Testa o treino de ritmo da microaula de Pulso.")
parser.add_argument("--resume", action="store_true", help="Verifica a retomada de uma prática após concluir outra.")
parser.add_argument("--port", type=int, default=5260)
args = parser.parse_args()
ROOT_URL = f"http://127.0.0.1:{args.port}"
STORE = "JSON.parse(localStorage.getItem('lacuna:v1'))"
server = subprocess.Popen(
    [os.environ.get("LACUNA_TEST_PYTHON", sys.executable), "serve.py"],
    cwd=ROOT,
    env={**os.environ, "PORT": str(args.port)},
    stdout=subprocess.DEVNULL,
)
errors = []


def start():
    for _ in range(80):
        try:
            with build_opener(ProxyHandler({})).open(
                ROOT_URL + "/api/health", timeout=0.5
            ) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.08)
    raise RuntimeError("O servidor de teste não abriu.")


def nav(page, route):
    page.goto(ROOT_URL + "/#/" + route)
    expect(page.locator("#main")).to_have_attribute("data-view", route)
    page.locator("#main h1").first.wait_for()


def current(page):
    return page.evaluate(
        f"""() => {{const h={STORE}.hub, r=h.runs[location.hash.split('/')[2]];return r?.ids[r.index]}}"""
    )


def answer(page, q, value=None):
    v = q["validator"] if value is None else value
    form = page.locator("#hub-answer")
    if q["format"] == "order":
        for target, label in enumerate(v):
            items = form.locator(".order-items li")
            ix = items.locator("span").all_text_contents().index(label)
            while ix > target:
                items.nth(ix).locator('[data-shift="-1"]').click()
                ix -= 1
    elif q["options"]:
        form.get_by_label(v, exact=True).check()
    else:
        form.locator("[name=answer]").fill(v)
    form.get_by_role("button", name="Conferir resposta").click()
    expect(page.locator(".hub-feedback")).to_be_visible()


def finish(page, visited=None):
    page.wait_for_url("**/#/atividade/*")
    page.locator("#hub-answer, [data-hub=advance]").first.wait_for()
    total = page.locator("progress[aria-label='Questões concluídas']").get_attribute("max")
    n = 0
    while (
        page.locator("[data-hub=advance]").count()
        or page.locator("#hub-answer").count()
    ):
        q = BANK[current(page)]
        if visited is not None:
            visited.append(q["id"])
        if page.locator("#hub-answer").count():
            answer(page, q)
        page.locator("[data-hub=advance]").click()
        n += 1
        assert n <= int(total)
    return n


def audit(page, label):
    overflow = page.evaluate("document.documentElement.scrollWidth-innerWidth")
    assert overflow <= 1, (label, "overflow", overflow)
    if args.axe:
        page.evaluate(args.axe.read_text())
        found = page.evaluate(
            """async () => (await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})).violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)}))"""
        )
        print(f"axe {label}: {json.dumps(found, ensure_ascii=False)}", flush=True)
        assert not found, (label, found)


def ribbon_practice(browser, equivalent):
    page = browser.new_page(viewport=dict(width=args.width, height=args.height), reduced_motion="reduce")
    nav(page, "explorar")
    page.get_by_role("link", name="Matemática").click()
    track = page.locator("article").filter(has_text="Operações e frações")
    track.get_by_role("link", name="Ver trilha").click()
    page.get_by_role("link", name="Partes de um inteiro").click()
    page.get_by_role("button", name="Começar prática").click()
    question = BANK["mat-fracoes.1"]
    answer(page, question, "2/9")
    feedback = page.locator(".hub-feedback p").inner_text()
    page.get_by_role("button", name="Pedir pista 1 de 2").press("Enter")
    expect(page.locator("#hint-1")).to_be_focused()
    expect(page.locator(".hint-line")).to_have_text("Pista 1. " + question["hints"][0])
    assert feedback != question["hints"][0]
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Pedir pista 2 de 2")).to_be_focused()
    page.keyboard.press("Enter")
    last_hint = page.locator("#hint-2")
    expect(last_hint).to_have_text("Pista 2. " + question["hints"][1])
    expect(last_hint).to_be_focused()
    expect(last_hint).to_have_css("animation-name", "none")
    page.keyboard.press("Tab")
    field = page.locator("#hub-answer [name=answer]")
    expect(field).to_be_focused()
    audit(page, "pistas da prática")
    page.reload()
    expect(page.locator(".hint-line")).to_have_count(2)
    expect(field).to_have_value("2/9")
    answer(page, question, equivalent)
    expect(page.locator(".hub-feedback strong")).to_have_text("Acertou!")
    page.get_by_role("button", name="Próxima questão").click()
    page.locator("#hub-answer").wait_for()
    next_question = BANK[current(page)]
    expect(page.get_by_text(next_question["prompt"], exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text(next_question["prompt"], exact=True)).to_be_visible()
    if equivalent == "1/2":
        seen = {question["id"]}
        for _ in range(8):
            item = BANK[current(page)]
            expect(page.get_by_text(item["prompt"], exact=True)).to_be_visible()
            answer(page, item)
            expect(page.locator(".hub-feedback strong")).to_have_text("Acertou!")
            seen.add(item["id"])
            page.locator("[data-hub=advance]").click()
        expect(page.get_by_role("link", name="Voltar à trilha")).to_be_visible()
        assert seen == {f"mat-fracoes.{i}" for i in (1, 2, 3, 7, 8, 9, 10, 11, 12)}
    page.close()


def install_camera_fixture(page, deny_first=False):
    # A canvas-backed video track exercises the real preview and motion sampler.
    page.evaluate("""denyFirst => {
      window.cameraCalls = 0;
      window.frameReads = 0;
      const read = CanvasRenderingContext2D.prototype.getImageData;
      CanvasRenderingContext2D.prototype.getImageData = function(...args) {
        if (this.canvas.width === 48 && this.canvas.height === 36) frameReads++;
        return read.apply(this, args);
      };
      navigator.mediaDevices.getUserMedia = async constraints => {
        if (constraints.audio !== false) throw Error("Unexpected audio request");
        if (++cameraCalls === 1 && denyFirst) throw new DOMException("Denied", "NotAllowedError");
        const canvas = document.createElement("canvas");
        canvas.width = 192; canvas.height = 144;
        const ctx = canvas.getContext("2d");
        window.frameAt = (x,y, color="white", background="black", width=32) => {
          ctx.fillStyle = background; ctx.fillRect(0,0,192,144);
          ctx.fillStyle = color; ctx.fillRect(x,y,width,20);
        };
        window.fixtureStream = canvas.captureStream(25);
        frameAt(130,10);
        return fixtureStream;
      };
    }""", deny_first)


def install_output_meter(page):
    page.evaluate("""() => {
      const connect = AudioNode.prototype.connect;
      AudioNode.prototype.connect = function(target, ...args) {
        if (target === this.context.destination) {
          window.meter = this.context.createAnalyser();
          window.meter.fftSize = 16384;
          connect.call(this, window.meter);
        }
        return connect.call(this, target, ...args);
      };
    }""")


def output_peak(page):
    return page.evaluate("""async () => {
      let peak = 0;
      for (let i = 0; i < 8; i++) {
        await new Promise(r => requestAnimationFrame(r));
        if (!window.meter) continue;
        const data = new Float32Array(meter.fftSize);
        meter.getFloatTimeDomainData(data);
        peak = Math.max(peak, ...data.map(Math.abs));
      }
      return peak;
    }""")


def camera_preference(browser, blocked):
    page = browser.new_page(viewport={"width": 320, "height": 640}, has_touch=True)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.add_init_script("""window.autoRequests = 0;
            navigator.mediaDevices.getUserMedia = async () => {
                autoRequests++;
                throw Error("Unexpected camera request");
            };""")
        if blocked:
            page.add_init_script("""Object.defineProperty(window, 'sessionStorage', {
                get() { throw new DOMException('Blocked', 'SecurityError'); }
            })""")
        nav(page, "licao/mus-pulso")
        if not blocked:
            page.evaluate("sessionStorage.setItem('lacuna:drum-camera:v1', '{')")
        kit = page.get_by_role("group", name="Bateria experimental")
        remember = kit.get_by_label("Lembrar ajustes nesta aba")
        height = kit.get_by_label("Altura das zonas")
        progress = page.evaluate("localStorage.getItem('lacuna:v1')")
        for reopened in (False, True):
            expect(kit.get_by_role("button", name="Abrir câmera 3D")).to_be_visible()
            assert page.evaluate("autoRequests") == 0
            install_camera_fixture(page)
            kit.get_by_role("button", name="Abrir câmera 3D").tap()
            kit.get_by_text("Ajustar câmera", exact=True).click()
            restored = reopened and not blocked
            assert remember.is_checked() == restored
            expect(height).to_have_value("15" if restored else "22")
            if not reopened:
                remember.check()
                height.select_option("15")
            kit.locator("[data-pad=a]").press("a")
            expect(kit.locator("[role=status]")).to_have_text("Bumbo")
            kit.locator("[data-pad=s]").tap()
            expect(kit.locator("[role=status]")).to_have_text("Chimbal")
            assert page.evaluate("localStorage.getItem('lacuna:v1')") == progress
            if not reopened:
                page.reload()
    finally:
        page.close()


def first_air_hit(browser):
    page = browser.new_page(viewport={"width": 320, "height": 640}, has_touch=True)
    try:
        nav(page, "licao/mus-pulso")
        kit = page.get_by_role("group", name="Bateria experimental")
        install_camera_fixture(page)
        install_output_meter(page)
        kit.get_by_label("Som da bateria").check()
        kit.get_by_role("button", name="Abrir câmera 3D").tap()
        expect(kit.locator("video")).to_be_visible()
        kit.get_by_label("Movimento experimental").check()
        # Drive only the video pixels. DevTools must not grant user activation.
        cdp = page.context.new_cdp_session(page)
        result = cdp.send("Runtime.evaluate", {
            "expression": """(async () => {
                const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
                await wait(5500);
                if (navigator.userActivation.isActive || window.meter)
                    throw Error('Expected idle page before the first gesture');
                for (const y of [10, 24, 40, 60, 80, 98]) {
                    frameAt(130, y);
                    await wait(90);
                }
                const samples = new Float32Array(window.meter?.fftSize || 0);
                window.meter?.getFloatTimeDomainData(samples);
                return Math.max(0, ...samples.map(Math.abs));
            })()""",
            "awaitPromise": True, "returnByValue": True, "userGesture": False,
        })
        cdp.detach()
        assert "exceptionDetails" not in result, result
        gesture = result["result"]["value"]
        expect(kit.locator("[data-first-stroke]")).to_have_text("Batida detectada.")
        expect(kit.get_by_role("status")).to_have_text("Bumbo")
        assert gesture > 0.001, ("primeiro gesto", gesture)
        page.evaluate("window.meter = null")
        kit.locator("[data-pad=a]").tap()
        touch = output_peak(page)
        assert touch > 0.001, ("toque", touch)
        print(f"Primeiro gesto {gesture:.4f}; toque posterior {touch:.4f}", flush=True)
    finally:
        page.close()


def camera_scene(page, kit):
    button = kit.locator("[data-camera]")
    video = kit.locator("video")
    install_camera_fixture(page, deny_first=True)
    expect(video).to_be_hidden()
    assert page.evaluate("cameraCalls") == 0
    await_open = kit.get_by_role("button", name="Abrir câmera 3D")
    await_open.tap()
    expect(kit.get_by_role("status")).to_contain_text("Câmera indisponível")
    await_open.tap()
    expect(video).to_be_visible()
    expect(kit.get_by_role("status")).not_to_contain_text("Câmera indisponível")
    kit.locator("[data-pad=a]").press("Enter")
    expect(kit.get_by_role("status")).to_have_text("Bumbo")
    expect(video).to_have_class("mirrored")
    scene = kit.locator(".drum-stage")
    kick = kit.locator("[data-pad=a]")
    hat = kit.locator("[data-pad=s]")
    for width, height in [(320, 640), (740, 360)]:
        page.set_viewport_size({"width": width, "height": height})
        audit(page, "pads com câmera")
        bounds = scene.bounding_box()
        assert abs(bounds["width"] / bounds["height"] - 4/3) < 0.02
        for pad in (kick, hat):
            box = pad.bounding_box()
            assert box["width"] >= 44 and box["height"] >= 44
    page.set_viewport_size({"width": 320, "height": 640})
    help_text = kit.get_by_text("Enquadre o tronco", exact=False)
    summary = kit.locator("summary").filter(has_text="Como tocar com a câmera")
    expect(help_text).to_be_visible()
    assert help_text.bounding_box()["y"] + help_text.bounding_box()["height"] <= scene.bounding_box()["y"]
    summary.press("Enter")
    expect(help_text).to_be_hidden()
    expect(summary).to_be_focused()
    first_stroke = kit.locator("[data-first-stroke]")
    page.emulate_media(reduced_motion="no-preference")
    kick.press("Enter")
    expect(kit.get_by_role("status")).to_have_text("Bumbo")
    hat.tap()
    expect(kit.get_by_role("status")).to_have_text("Chimbal")
    expect(first_stroke).to_be_empty()
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_timeout(230)
    kick.press("s")
    assert scene.evaluate("el=>el.getAnimations({subtree:true}).length") == 0
    kit.evaluate("""el => {
      window.strikes = [];
      el.addEventListener('click', e => {
        const pad = e.target.closest('[data-pad]');
        if (pad) strikes.push(pad.dataset.pad);
      });
    }""")
    def measure_reads(label):
        start = page.evaluate("frameReads")
        page.wait_for_timeout(780)
        count = page.evaluate("frameReads") - start
        print(f"{label}: {count} leituras em 780 ms", flush=True)
        return count

    assert measure_reads("Gestos desligados") == 0
    warning = kit.locator("[data-light-warning]")
    page.evaluate("frameAt(130,10,'white','#888')")
    kit.get_by_label("Movimento experimental").check()
    warning.evaluate("""el => {
      window.lightUpdates = [];
      new MutationObserver(() => lightUpdates.push(el.textContent))
        .observe(el, {childList:true, subtree:true});
    }""")
    page.wait_for_timeout(300)
    assert measure_reads("Gestos ligados, quadro estável") == 0
    page.evaluate("frameAt(130,10)")
    page.wait_for_timeout(350)
    page.evaluate("frameAt(130,10,'white','#888')")
    page.wait_for_timeout(1400)
    assert page.evaluate("lightUpdates") == []
    page.evaluate("frameAt(130,10)")
    expect(warning).to_contain_text("Pouca luz")
    page.wait_for_timeout(350)
    page.evaluate("frameAt(130,10,'white','#888')")
    expect(warning).to_be_empty()
    assert page.evaluate("lightUpdates") == ["Pouca luz. Ilumine as mãos para facilitar o gesto.", ""]
    for y in (10,24,40,60,80,98):
        page.evaluate("y => frameAt(130,y,'white','#888')", y)
        page.wait_for_timeout(100)
    expect(first_stroke).to_have_text("Batida detectada.")
    assert page.evaluate("strikes") == ["a"]
    page.evaluate("strikes.length = 0")
    page.wait_for_timeout(600)
    assert page.evaluate("strikes") == []
    settings = kit.locator("summary").filter(has_text="Ajustar câmera")
    settings.focus()
    stage_position = scene.evaluate("el => el.getBoundingClientRect().top + scrollY")
    calls_before_settings = page.evaluate("cameraCalls")
    settings.press("Enter")
    expect(settings).to_be_focused()
    settings.press("Tab")
    expect(kit.get_by_label("Altura das zonas")).to_be_focused()
    page.keyboard.press("End")
    expect(kit.get_by_label("Altura das zonas")).to_have_value("29")
    kit.get_by_role("button", name="Redefinir altura").press("Enter")
    audit(page, "ajustes abertos")
    assert scene.evaluate("el => el.getBoundingClientRect().top + scrollY") == stage_position
    settings.press("Enter")
    expect(settings).to_be_focused()
    expect(kit.get_by_label("Altura das zonas")).to_be_hidden()
    assert scene.evaluate("el => el.getBoundingClientRect().top + scrollY") == stage_position
    assert page.evaluate("cameraCalls") == calls_before_settings
    page.wait_for_timeout(250)
    for y in (10, 24, 40, 60, 80, 98):
        page.evaluate("y => frameAt(130,y,'white','#888')", y)
        page.wait_for_timeout(100)
    assert page.evaluate("strikes") == ["a"]
    page.evaluate("strikes.length = 0")
    settings.press("Enter")
    sensitivity = kit.get_by_label("Sensibilidade do gesto")
    expect(sensitivity).to_have_value("8")
    for setting, expected_hits in [("8", []), ("6", ["a"]), ("8", [])]:
        page.evaluate("frameAt(130,52,'black','black')")
        page.wait_for_timeout(650)
        sensitivity.select_option(setting)
        page.wait_for_timeout(200)
        for y in (52, 60, 68, 76, 84, 92):
            page.evaluate("y => frameAt(130,y)", y)
            page.wait_for_timeout(100)
        page.wait_for_timeout(650)
        assert page.evaluate("strikes") == expected_hits
        page.evaluate("strikes.length = 0")
    sensitivity.select_option("6")
    # Small jitter entirely inside the strike band cannot arm a stroke.
    for y in (78, 80, 78, 80, 78):
        page.evaluate("y => frameAt(130,y)", y)
        page.wait_for_timeout(110)
    assert page.evaluate("strikes") == []
    # Change exposure globally, then move a narrow marker down the gap between pads.
    for background in ("#aaa", "#444", "black"):
        page.evaluate("bg => frameAt(94,10,'white',bg,4)", background)
        page.wait_for_timeout(180)
    for y in (10, 34, 62, 92):
        page.evaluate("y => frameAt(94,y,'white','black',4)", y)
        page.wait_for_timeout(100)
    page.wait_for_timeout(650)
    assert page.evaluate("strikes") == []

    sensitivity.select_option("8")
    kit.get_by_label("Som da bateria").check()
    page.evaluate("""() => {
      window.voices = [];
      for (const [type, pad] of [[OscillatorNode,'a'], [AudioBufferSourceNode,'s']]) {
        const start = type.prototype.start;
        type.prototype.start = function(...args) {
          voices.push(pad);
          return start.apply(this, args);
        };
      }
    }""")
    # Absolute deadlines avoid accumulating a round trip per synthetic frame.
    snapshots = page.evaluate("""async () => {
      const period = 60000 / 90;
      const origin = performance.now();
      const waitUntil = t => new Promise(resolve =>
        setTimeout(resolve, Math.max(0, origin + t - performance.now())));
      const result = [];
      const beats = [130, 32, 130, 32, null, 130, 32, 130, 32];
      for (const [i, x] of beats.entries()) {
        if (x !== null) {
          for (const [j, y] of [10, 24, 40, 60, 80, 98].entries()) {
            await waitUntil(i * period + j * 85);
            frameAt(x, y);
          }
        }
        await waitUntil((i + 1) * period - 5);
        result.push([[...strikes], [...voices]]);
      }
      return result;
    }""")
    played = []
    for note, snapshot in zip("asas-asas", snapshots, strict=True):
        if note != "-":
            played.append(note)
        assert snapshot == [played, played], (note, snapshot)
    page.evaluate("strikes.length = voices.length = 0")
    page.wait_for_timeout(650)
    expected = []
    for x, pad, color in [(130,"a","white"), (130,"a","red"), (32,"s","red")]:
        for y in (10,24,40,60,80,98):
            page.evaluate("args => frameAt(...args)", [x,y,color])
            page.wait_for_timeout(100)
            if y == 24:
                expect(kit.locator(f"[data-pad={pad}] [data-rearm]")).to_have_text("Desça para tocar")
        expect(kit.locator(f"[data-pad={pad}] [data-rearm]")).to_have_text("Levante a mão")
        # Hold the last frame beyond the rearm interval: no extra hit.
        page.wait_for_timeout(650)
        expected.append(pad)
        assert page.evaluate("strikes") == expected
        assert page.evaluate("voices") == expected
    height = kit.get_by_label("Altura das zonas")
    height.press("End")
    expect(height).to_have_value("29")
    page.set_viewport_size({"width": 390, "height": 700})
    audit(page, "zonas ajustadas")
    for pad in kit.locator("[data-pad]").all():
        assert pad.evaluate("""pad => {
          const band = getComputedStyle(pad, '::before');
          const model = getComputedStyle(pad.querySelector('i'));
          return Math.abs(parseFloat(band.top)/pad.clientHeight - 29/36) < 0.01
            && model.top === band.top && band.borderTopColor === 'rgb(255, 255, 255)'
            && band.outlineColor === 'rgb(33, 31, 50)'
            && band.animationName === 'none' && model.animationName === 'none';
        }""")
    for stop_y, hits in [(98, expected), (122, expected + ["a"])]:
        for y in range(10, stop_y + 1, 8):
            page.evaluate("y => frameAt(130,y,'red')", y)
            page.wait_for_timeout(75)
        page.wait_for_timeout(650)
        assert page.evaluate("strikes") == hits
    kit.get_by_role("button", name="Redefinir altura").tap()
    expect(height).to_have_value("22")
    def stroke(x):
        for y in (10, 24, 40, 60, 80, 98):
            page.evaluate("args => frameAt(...args)", [x, y, "red"])
            page.wait_for_timeout(100)
        page.wait_for_timeout(600)

    swap = kit.get_by_label("Trocar lados")
    for width, height_px in [(320, 640), (740, 360)]:
        page.set_viewport_size({"width": width, "height": height_px})
        size = kit.locator("[data-stage-size]")
        calls_before_resize = page.evaluate("cameraCalls")
        normal_width = scene.bounding_box()["width"]
        size.press("Enter")
        expect(size).to_be_focused()
        expect(size).to_have_text("Voltar ao tamanho normal")
        expanded = scene.bounding_box()
        print(f"Palco {width} px: {normal_width:.0f} → {expanded['width']:.0f} px", flush=True)
        assert expanded["width"] >= normal_width + 32
        assert abs(expanded["width"] / expanded["height"] - 4/3) < 0.02
        assert expanded["x"] >= 0 and expanded["x"] + expanded["width"] <= width + 1
        audit(page, "palco ampliado")
        expect(swap).not_to_be_checked()
        for swapped in (False, True):
            if swapped:
                swap.press("Space")
                expect(swap).to_be_focused()
            assert (kick.bounding_box()["x"] > hat.bounding_box()["x"]) == swapped
            assert scene.bounding_box()["y"] + scene.bounding_box()["height"] <= swap.bounding_box()["y"]
            for x, label in [(130, "Chimbal" if swapped else "Bumbo"),
                             (32, "Bumbo" if swapped else "Chimbal")]:
                before = page.evaluate("strikes.length")
                stroke(x)
                expect(kit.get_by_role("status")).to_have_text(label)
                assert page.evaluate("strikes.length") == before + 1
        kit.get_by_role("button", name="Praticar padrão", exact=True).tap()
        expect(kick).to_have_attribute("data-next", "")
        assert "Próximo" in kick.locator("span").evaluate("el=>getComputedStyle(el,'::before').content")
        kick.tap()
        expect(hat).to_have_attribute("data-next", "")
        kick.press("s")
        expect(kick).to_have_attribute("data-next", "")
        kit.get_by_role("button", name="Voltar ao toque livre").tap()
        size.tap()
        expect(size).to_have_text("Ampliar palco")
        assert abs(scene.bounding_box()["width"] - normal_width) < 1
        stroke(32)
        expect(kit.get_by_role("status")).to_have_text("Bumbo")
        assert page.evaluate("cameraCalls") == calls_before_resize
        swap.uncheck()
    kit.get_by_role("button", name="Praticar padrão", exact=True).tap()
    cue = scene.locator("[data-next]")
    expect(cue).to_have_attribute("data-pad", "a")
    assert "Próximo" in cue.locator("span").evaluate("el=>getComputedStyle(el,'::before').content")
    stroke(32)
    expect(kit.get_by_role("status")).to_have_text("Você tocou Chimbal. Tempo 1 de 4: Bumbo.")
    expect(cue).to_have_attribute("data-pad", "a")
    kit.get_by_role("button", name="Nova tentativa").press("Enter")
    for x, key in [(130,"a"), (32,"s"), (130,"a"), (32,"s")]:
        expect(cue).to_have_attribute("data-pad", key)
        stroke(x)
    expect(kit.get_by_role("status")).to_contain_text("Padrão concluído!")
    expect(cue).to_have_count(0)
    kit.get_by_role("button", name="Voltar ao toque livre").tap()
    page.set_viewport_size({"width": 320, "height": 640})
    kit.get_by_label("Som da bateria").uncheck()
    voice_count = page.evaluate("voices.length")
    kit.get_by_role("button", name="Praticar padrão com pausa").tap()
    stroke(130)
    rest = kit.get_by_role("button", name="Confirmar pausa")
    expect(rest).to_be_visible()
    hat.tap()
    expect(kit.get_by_role("status")).to_have_text("Você tocou Chimbal. Tempo 2 de 4: Pausa.")
    expect(cue).to_have_count(0)
    rest.press("Enter")
    expect(cue).to_have_attribute("data-pad", "s")
    expect(hat).to_be_focused()
    hat.press("s")
    kick.tap()
    expect(kit.get_by_role("status")).to_contain_text("Padrão concluído!")
    assert page.evaluate("voices.length") == voice_count
    kit.get_by_role("button", name="Voltar ao toque livre").tap()
    hat.tap()
    expect(kit.get_by_role("status")).to_have_text("Chimbal")
    height.press("Home")
    expect(height).to_have_value("15")
    page.set_viewport_size({"width": 320, "height": 640})
    sensitivity.select_option("6")
    button.press("Enter")
    expect(video).to_be_hidden()
    assert measure_reads("Câmera fechada") == 0
    assert page.evaluate("fixtureStream.getVideoTracks()[0].readyState") == "ended"
    await_open.tap()
    expect(video).to_be_visible()
    expect(height).to_have_value("22")
    expect(help_text).to_be_visible()
    expect(sensitivity).to_have_value("8")
    expect(first_stroke).to_be_empty()
    calls = page.evaluate("cameraCalls")
    page.evaluate("fixtureStream.getVideoTracks()[0].dispatchEvent(new Event('ended'))")
    expect(video).to_be_hidden()
    assert video.evaluate("el => el.srcObject === null")
    expect(await_open).to_be_visible()
    kick.tap()
    expect(kit.get_by_role("status")).to_have_text("Bumbo")
    kick.press("s")
    expect(kit.get_by_role("status")).to_have_text("Chimbal")
    assert page.evaluate("cameraCalls") == calls
    await_open.tap()
    expect(video).to_be_visible()
    page.get_by_role("link", name="Experimentar no laboratório").click()
    expect(kit).to_have_count(0)
    assert page.evaluate("fixtureStream.getTracks().every(t=>t.readyState==='ended')") is True
    page.go_back()
    expect(await_open).to_be_visible()
    page.evaluate("""() => {
      const open = navigator.mediaDevices.getUserMedia;
      navigator.mediaDevices.getUserMedia = async constraints => {
        navigator.mediaDevices.getUserMedia = open;
        const stream = await open(constraints);
        return new Promise(resolve => window.grantCamera = () => resolve(stream));
      };
    }""")
    await_open.tap()
    page.get_by_role("link", name="Experimentar no laboratório").click()
    expect(kit).to_have_count(0)
    page.evaluate("grantCamera()")
    assert page.evaluate("fixtureStream.getTracks().every(track => track.readyState === 'ended')")
    page.go_back()
    expect(await_open).to_be_visible()
    await_open.tap()
    expect(video).to_be_visible()
    # Exercise the interval fallback on the final blue stroke.
    video.evaluate("el => el.requestVideoFrameCallback = undefined")
    kit.get_by_label("Movimento experimental").check()
    assert measure_reads("Fallback ativo") > 0
    calls = page.evaluate("cameraCalls")
    voices = page.evaluate("voices.length")
    kit.evaluate("el => el.addEventListener('click', e => {if(e.target.closest('[data-pad]')) strikes.push('hit')})")
    # Blue-only movement must register once, then a stationary blue marker stays silent.
    initial_hits = page.evaluate("strikes.length")
    for y in (10,24,40,60,80,98):
        page.evaluate("y => frameAt(130,y,'blue')", y)
        page.wait_for_timeout(100)
    expect(kit.get_by_role("status")).to_have_text("Bumbo")
    page.wait_for_timeout(650)
    hits = page.evaluate("strikes.length")
    assert hits == initial_hits + 1
    page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', {configurable:true, value:true});
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    assert page.evaluate("fixtureStream.getTracks().every(track => track.readyState === 'ended')"), "camera live while hidden"
    reads_when_hidden = page.evaluate("frameReads")
    for y in (10,24,40,60,80,98):
        page.evaluate("y => frameAt(130,y)", y)
        page.wait_for_timeout(100)
    assert page.evaluate("frameReads") == reads_when_hidden
    assert measure_reads("Aba oculta") == 0
    page.evaluate("() => {delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))}")
    expect(await_open).to_be_visible()
    assert page.evaluate("[cameraCalls, voices.length, strikes.length]") == [calls, voices, hits]


def metronome_drill(browser):
    page = browser.new_page(viewport={"width": 320, "height": 640}, reduced_motion="reduce")
    try:
        nav(page, "licao/mus-pulso")
        kit = page.get_by_role("group", name="Bateria experimental")
        button = kit.locator("[data-metronome]")
        counter = kit.locator("[data-beat]")
        expect(counter).to_be_empty()
        install_output_meter(page)
        sound = kit.get_by_label("Som da bateria")
        kit.get_by_role("button", name="Praticar padrão com pausa").click()
        preview = kit.locator("[data-preview]")
        beat = kit.locator("[data-preview-beat]")
        guide = kit.locator("#drum-guide")
        expect(beat).to_be_empty()
        sound.check()
        kit.locator("[data-tempo]").select_option("90")
        saved = page.evaluate("localStorage.getItem('lacuna:v1')")
        install_camera_fixture(page)
        kit.get_by_role("button", name="Abrir câmera 3D").click()
        expect(kit.locator("video")).to_be_visible()
        page.evaluate("""() => {
          window.noteStarts = [];
          for (const type of [OscillatorNode, AudioBufferSourceNode]) {
            const start = type.prototype.start;
            type.prototype.start = function(...args) {
              noteStarts.push(type.name);
              return start.apply(this, args);
            };
          }
        }""")
        button.click()
        expect(preview).to_be_disabled()
        preview.evaluate("el => el.click()")
        expect(beat).to_be_empty()
        button.click()
        expect(preview).to_be_enabled()
        before = page.evaluate("noteStarts.length")
        # Mute inside the 180 ms kick, then sample recent audio, not its history.
        remaining = preview.evaluate("""async el => {
          el.click();
          await new Promise(r => setTimeout(r, 25));
          const sound = el.closest('fieldset').querySelector('input[type=checkbox]');
          meter.fftSize = 256;
          sound.click();
          await new Promise(r => setTimeout(r, 40));
          const samples = new Float32Array(256);
          meter.getFloatTimeDomainData(samples);
          return Math.max(...samples.map(Math.abs));
        }""")
        assert remaining == 0, ("sinal digital após mute", remaining)
        expect(beat).to_have_text("Tempo 3 · Chimbal")
        assert output_peak(page) == 0
        expect(beat).to_be_empty()
        sound.check()
        page.wait_for_timeout(900)
        assert page.evaluate("n => noteStarts.slice(n)", before) == ["OscillatorNode"]
        assert output_peak(page) == 0
        expect(preview).to_have_text("Prévia do padrão")
        expect(button).to_be_enabled()
        preview.click()
        page.evaluate("""() => {
          Object.defineProperty(document,'hidden',{configurable:true,value:true});
          document.dispatchEvent(new Event('visibilitychange'));
          delete document.hidden;
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
        after_hide = page.evaluate("noteStarts.length")
        page.wait_for_timeout(2900)
        assert page.evaluate("noteStarts.length") == after_hide
        assert output_peak(page) == 0
        assert page.evaluate("fixtureStream.getTracks().every(t => t.readyState === 'ended')")
        expect(kit.get_by_role("button", name="Abrir câmera 3D")).to_be_visible()
        expect(button).to_be_enabled()
        expect(preview).to_have_text("Prévia do padrão")
        expect(guide).to_have_attribute("data-step", "0")
        preview.click()
        expect(button).to_be_disabled()
        for label in ("Tempo 1 · Bumbo", "Tempo 2 · Pausa", "Tempo 3 · Chimbal", "Tempo 4 · Bumbo"):
            expect(beat).to_have_text(label)
            if "Pausa" in label:
                page.wait_for_timeout(100)
                assert output_peak(page) == 0
            else:
                assert output_peak(page) > 0.001
        expect(beat).to_be_empty()
        expect(guide).to_have_attribute("data-step", "0")
        assert page.evaluate("localStorage.getItem('lacuna:v1')") == saved
        sound.uncheck()
        preview.click()
        expect(beat).to_have_text("Tempo 1 · Bumbo")
        assert output_peak(page) == 0
        kit.get_by_role("button", name="Voltar ao toque livre").click()
        expect(button).to_be_enabled()
        assert beat.text_content() == ""

        counter.evaluate("""el => {
          window.ticks = [];
          new MutationObserver(() => { if (el.textContent) ticks.push(performance.now()) })
            .observe(el, {childList:true});
        }""")
        for bpm in (60, 90):
            kit.locator("[data-tempo]").select_option(str(bpm))
            page.evaluate("ticks.length = 0")
            button.click()
            expect(counter).to_have_text("Tempo 3")
            times = page.evaluate("ticks.slice(0,3)")
            gaps = [round(b-a) for a,b in zip(times,times[1:])]
            assert len(gaps) == 2 and all(abs(g-60000/bpm) < 100 for g in gaps), gaps
            print(f"{bpm} BPM: {gaps} ms", flush=True)
            assert output_peak(page) == 0
            kit.locator("[data-pad=a]").press("a")
            expect(kit.get_by_role("status")).to_have_text("Bumbo")
            button.click()
            expect(counter).to_be_empty()
            page.wait_for_timeout(1050)
            assert page.evaluate("ticks.length") == 3
        sound.check()
        button.click()
        assert output_peak(page) > 0.001
        page.evaluate("""() => {
          Object.defineProperty(document,'hidden',{configurable:true,value:true});
          document.dispatchEvent(new Event('visibilitychange'));
          delete document.hidden;
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
        expect(button).to_have_text("Iniciar metrônomo")
        expect(counter).to_be_empty()
        button.click()
        page.get_by_role("link", name="Experimentar no laboratório").click()
        expect(button).to_have_count(0)
        page.go_back()
        expect(button).to_have_text("Iniciar metrônomo")
        expect(counter).to_be_empty()
    finally:
        page.close()


def pulse_drill(page):
    nav(page, "explorar")
    page.get_by_role("link", name="Música e instrumentos").tap()
    page.locator("article").filter(has_text="Ritmo e pulsação").get_by_role("link", name="Ver trilha").tap()
    page.get_by_role("link", name="Encontrar o pulso").tap()
    page.get_by_role("button", name="Um segundo").tap()
    expect(page.locator("#mini-that")).to_contain_text("Isso!")
    saved = page.evaluate("localStorage.getItem('lacuna:v1')")
    kit = page.get_by_role("group", name="Bateria experimental")
    camera_scene(page, kit)
    install_output_meter(page)
    kit.get_by_label("Som da bateria").check()
    kick = kit.get_by_role("button", name="Bumbo · A")
    for key, name in [("a", "Bumbo"), ("s", "Chimbal")]:
        if key == "a":
            kick.tap()
        else:
            kick.press(key)
        expect(kit.get_by_role("status")).to_have_text(name)
        peak = output_peak(page)
        assert peak > 0.001, (name, peak)
        print(name, "pico", peak)
    kit.get_by_label("Som da bateria").uncheck()
    kit.get_by_role("button", name="Praticar padrão", exact=True).tap()
    message = kit.get_by_role("status")
    expect(message).to_have_text("Tempo 1 de 4: Bumbo.")
    kick.press("a")
    kick.press("a")
    expect(message).to_have_text("Você tocou Bumbo. Tempo 2 de 4: Chimbal.")
    kit.get_by_role("button", name="Nova tentativa").press("Enter")
    expect(kick).to_be_focused()
    expect(message).to_have_text("Tempo 1 de 4: Bumbo.")
    for _ in range(2):
        kick.tap()
        kick.press("s")
    expect(message).to_contain_text("Padrão concluído!")
    kit.get_by_role("button", name="Voltar ao toque livre").tap()
    kick.press("s")
    expect(message).to_have_text("Chimbal")
    drill = page.get_by_role("group", name="Ritmo em quatro tempos")
    beat = drill.get_by_role("button", name="Batida")
    rest = drill.get_by_role("button", name="Pausa")
    retry = drill.get_by_role("button", name="Tentar de novo")
    demo = drill.get_by_role("button", name="Ver demonstração", include_hidden=True)
    model = drill.locator(".pulse-model")
    expect(demo).to_be_hidden()
    expect(model.locator("li")).to_have_text(["Batida", "Pausa", "Batida", "Batida"])
    page.emulate_media(reduced_motion="no-preference")
    model.evaluate("""el => {
        window.played = [];
        el.addEventListener('animationend', e => {
            window.played.push([Array.from(el.children).indexOf(e.target), Math.round(e.elapsedTime * 1000)]);
            el.dataset.finishedSteps = window.played.length;
        });
    }""")
    demo.press("Enter")
    expect(model).to_have_attribute("data-finished-steps", "4")
    assert page.evaluate("window.played") == [[i, 600] for i in range(4)]
    demo.tap()
    retry.tap()
    assert model.evaluate("el => el.getAnimations({subtree:true}).length") == 0
    page.emulate_media(reduced_motion="reduce")
    expect(demo).to_be_hidden()
    expect(model).to_be_visible()
    for _ in range(4):
        beat.tap()
    expect(drill.get_by_role("status")).to_contain_text("No tempo 2, o modelo pede pausa.")
    expect(retry).to_be_focused()
    retry.press("Enter")
    expect(beat).to_be_focused()
    for button in (beat, rest, beat, beat):
        button.press("Space")
    expect(drill.get_by_role("status")).to_contain_text("Acertou os quatro tempos!")
    audit(page, "treino de pulso")
    assert page.evaluate("localStorage.getItem('lacuna:v1')") == saved
    page.get_by_role("button", name="Começar prática").click()
    assert finish(page) == 7
    nav(page, "licao/mat-fracoes")
    page.get_by_role("button", name="Começar prática").click()
    field = page.locator("#hub-answer input[name=answer]")
    field.press_sequentially("as")
    expect(field).to_have_value("as")


def resume_after_completion(page):
    nav(page, "trilha/mat-bases")
    page.get_by_role("link", name="Partes de um inteiro").click()
    page.get_by_role("button", name="Começar prática").click()
    field = page.locator("#hub-answer input[name=answer]")
    answer(page, BANK["mat-fracoes.1"], "2/9")
    page.locator("#lumi-handle").click()
    page.locator("[data-talk=hint]").click()
    hint = page.locator("#hint-1")
    expect(hint).to_be_focused()
    text = BANK["mat-fracoes.1"]["hints"][0]
    assert page.locator("body").aria_snapshot().count(text) == 1
    live = page.locator('[aria-live]:not([aria-live="off"]), [role=status], [role=alert], [role=log]')
    assert all(text not in region for region in live.all_text_contents())
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Pedir pista 2 de 2")).to_be_focused()
    page.keyboard.press("Tab")
    expect(field).to_be_focused()
    first_hint = page.locator("#hint-1").inner_text()
    page.get_by_role("link", name="Pausar e voltar ao painel").click()
    resume = page.get_by_role("link", name="Continuar atividade", exact=True)
    expect(resume).to_be_visible()
    nav(page, "trilha/mat-bases")
    page.get_by_role("link", name="Repartir em grupos").click()
    page.get_by_role("button", name="Começar prática").click()
    assert finish(page) == 3
    page.get_by_role("link", name="Ver recomendação").click()
    page.reload()
    expect(resume).to_be_visible()
    expect(resume).to_have_accessible_description("Partes de um inteiro")
    audit(page, "retomada no painel")
    resume.press("Enter")
    expect(page.get_by_role("heading", name=BANK["mat-fracoes.1"]["prompt"])).to_be_visible()
    expect(field).to_have_value("2/9")
    expect(page.locator("#hint-1")).to_have_text(first_hint)


def journey(page):
    page.add_init_script("""
      window.mediaRequests=0;
      if (navigator.mediaDevices) Object.defineProperty(navigator.mediaDevices,'getUserMedia',{
        value: async () => { window.mediaRequests++; throw new DOMException('Permission denied','NotAllowedError'); }
      });
    """)
    nav(page, "")
    page.get_by_role("link", name="Começar a aprender").click()
    page.get_by_role("link", name="Pular e explorar").click()
    expect(page.locator(".area-tile")).to_have_count(10)
    audit(page, "explorar")
    bot = page.locator("#lumi-handle")
    handle = bot.bounding_box()
    rail = page.locator(".lumi-rail").bounding_box()
    page.mouse.move(handle["x"] + 23, handle["y"] + 23)
    page.mouse.down()
    page.mouse.move(rail["x"] + rail["width"] - 20, handle["y"] + 23, steps=8)
    page.mouse.up()
    assert page.evaluate(f"{STORE}.hub.position") > 0.65
    bot.press("Home")
    assert page.evaluate(f"{STORE}.hub.position") == 0.5
    # Access the main heading and radios through browser accessibility semantics.
    assert "Explore as áreas" in page.locator("#main").aria_snapshot()

    page.locator('a[href="#/area/matematica"]').click()
    page.locator("[data-hub=diagnostic]").click()
    assert finish(page) == 6
    page.get_by_role("link", name="Ver recomendação").click()
    audit(page, "painel")
    nav(page, "trilha/mat-bases")
    page.get_by_role("button", name="Lista", exact=True).press("Enter")
    expect(page.locator("ol.skill-path")).not_to_have_class("skill-path map")
    page.get_by_role("link", name="Repartir em grupos").press("Enter")
    page.locator("[data-hub=mini]").first.click()
    expect(page.locator("#mini-that")).not_to_be_empty()
    page.locator("[data-hub=lesson]").click()
    q = BANK[current(page)]
    if q["options"]:
        wrong = next(o for o in q["options"] if o != q["validator"])
    else:
        wrong = "999"
    answer(page, q, wrong)
    page.locator("#lumi-handle").click()
    page.locator("[data-talk=hint]").click()
    expect(page.locator(".hint-line")).to_have_count(1)
    page.reload()
    expect(page.locator(".hint-line")).to_have_count(1)
    audit(page, "atividade-com-pista")
    assert finish(page) == 3
    nav(page, "perfil")
    page.locator("[name=name]").fill("Leo <3")
    page.get_by_label("Música e instrumentos", exact=True).check()
    page.get_by_role("button", name="Salvar preferências").click()
    nav(page, "colecao")
    page.locator("[data-hub=buy][data-value=scarf]").click()
    page.locator("[data-hub=equip][data-value=scarf]").click()
    nav(page, "lumi")
    page.locator("label.swatch-option").filter(has_text="Menta").click()
    expect(page.locator("input[name=color][value=mint]")).to_be_checked()
    page.locator("#lumi-name").fill("Órbita")
    page.locator("#lumi-form button[type=submit]").click()
    nav(page, "configuracoes")
    page.locator("[data-setting=theme]").select_option("dark")
    page.locator("[data-setting=large]").check()
    page.locator("[data-setting=contrast]").check()
    page.locator("#reduce-motion").check()
    page.reload()
    expect(page.locator("body")).to_have_attribute("data-theme", "dark")
    nav(page, "perfil")
    expect(page.get_by_role("heading", name="🌱 Leo <3")).to_be_visible()
    audit(page, "perfil-escuro-ampliado")
    # local test clock: no change to records or reward balances.
    page.clock.install()
    page.clock.set_system_time(
        page.evaluate("new Date(Date.now()+3*86400000).toISOString()")
    )
    nav(page, "revisoes")
    page.locator("[data-hub=review]").first.click()
    assert finish(page) == 1
    assert (
        page.evaluate(
            f"{STORE}.hub.events.filter(e=>e.type==='review_completed').length"
        )
        == 1
    )
    nav(page, "experiencia/ritmo~mus-pulso")
    page.locator("[data-lab=metro]").click()
    for _ in range(4):
        page.locator("[data-lab=tap]").press("Enter")
    expect(page.locator("#tap-result")).to_contain_text("Diferença média")
    page.locator("[data-lab=metro]").click()
    page.locator("[data-lab=sound]").click()
    assert page.evaluate("window.mediaRequests") == 0
    nav(page, "experiencia/notas~mus-altura")
    page.locator("[data-lab=note]").nth(0).click()
    page.locator("[data-lab=note]").nth(2).click()
    expect(page.locator("#note-readout")).to_contain_text("subiu")
    nav(page, "experiencia/movimento~fis-grafico")
    page.locator("[data-range=vel]").fill("-2")
    expect(page.locator("#motion-value")).to_contain_text("= -6 m")
    nav(page, "experiencia/cubo~cub-inversa")
    page.locator("[data-lab=case]").click()
    page.locator("[data-lab=inverse]").click()
    for f in ["U", "R"]:
        page.locator(f"[data-lab=turn][data-value={f}]").press("Enter")
    expect(page.locator("#cube-state")).to_contain_text("Treino concluído")
    page.locator("[data-lab=cube-view]").click()
    audit(page, "cubo-3d")
    page.get_by_role("link", name="Voltar à microaula").click()
    expect(page.locator("h1")).to_have_text("Desfazer uma sequência")
    # Confirm v1 read, current customisation and local data after another navigation.
    nav(page, "classico")
    expect(page.locator(".knowledge-graph svg")).to_be_visible()
    assert page.evaluate(f"{STORE}.lumi.color") == "mint"
    assert page.evaluate(f"{STORE}.hub.outfit") == "scarf"
    print("Jornada completa:", args.browser, args.width, args.height, flush=True)


def sweep(page):
    lessons = [l for a in PACKS for t in a["tracks"] for l in t["lessons"]]
    questions = [q for l in lessons for q in l["questions"]]
    expected = Counter(q["id"] for q in questions)
    assert all(count == 1 for count in expected.values()), "ID duplicado no catálogo"
    visited = []
    for area in PACKS:
        for track in area["tracks"]:
            nav(page, "trilha/" + track["id"])
            for lesson in track["lessons"]:
                page.get_by_role("link", name=lesson["title"], exact=True).click()
                page.locator("[data-hub=lesson]").click()
                count = sum(q["role"] == "practice" for q in lesson["questions"])
                assert finish(page, visited) == count
                page.get_by_role("link", name="Voltar à trilha").click()
            page.locator("[data-hub=checkpoint]").click()
            finish(page, visited)
        print("Percurso completo:", area["title"], flush=True)
    assert Counter(visited) == Counter(
        q["id"] for q in questions if q["role"] in ("practice", "checkpoint")
    )
    completed = page.evaluate(
        f"{STORE}.hub.events.filter(e=>e.type==='lesson_completed').map(e=>e.target)"
    )
    assert Counter(completed) == Counter(l["id"] for l in lessons)
    print(f"{len(lessons)} microaulas e {len(visited)} itens de prática e verificação.", flush=True)
    for area in PACKS:
        nav(page, "area/" + area["id"])
        page.locator("[data-hub=diagnostic]").click()
        count = sum(q["role"] == "diagnostic" for t in area["tracks"]
                    for l in t["lessons"] for q in l["questions"])
        assert finish(page, visited) == count
    page.clock.install()
    reviews = {l["id"]: sum(q["role"] == "review" for q in l["questions"]) for l in lessons}
    for number in range(1, max(reviews.values()) + 1):
        page.clock.set_system_time(
            page.evaluate("new Date(Date.now()+3*86400000).toISOString()")
        )
        for lesson_id, count in reviews.items():
            if number <= count:
                nav(page, "revisoes")
                page.locator(f'[data-hub=review][data-value="{lesson_id}"]').click()
                assert finish(page, visited) == 1
        print("Rodada de revisões", number, flush=True)
    nav(page, "revisoes")
    assert not page.locator("[data-hub=review]").count()
    assert Counter(visited) == expected
    correct = page.evaluate(
        f"{STORE}.hub.events.filter(e=>e.type==='practice_correct').map(e=>e.question)"
    )
    assert Counter(correct) == expected
    print(f"{len(expected)} itens distintos corrigidos pela interface.", flush=True)


def screens(page):
    routes = [
        "",
        "boas-vindas",
        "trilha/mat-bases",
        "licao/mat-grupos",
        "classico",
        "aula/N16",
        "lumi",
        "diagnostico",
        "configuracoes",
        "revisoes",
        "colecao",
        "laboratorio",
        "experiencia/ritmo",
        "experiencia/cubo",
    ]
    for theme in ["light", "dark"]:
        nav(page, "configuracoes")
        page.locator("[data-setting=theme]").select_option(theme)
        for route in routes:
            nav(page, route)
            audit(page, theme + " " + route)
    # 640 CSS pixels at 200% page zoom correspond to 320 CSS pixels of reflow.
    page.set_viewport_size({"width": 320, "height": 650})
    for route in routes:
        nav(page, route)
        overflow = page.evaluate("document.documentElement.scrollWidth-innerWidth")
        assert overflow <= 1, (route, "320 CSS px", overflow)
    print("14 rotas em dois temas e reflow a 320 CSS px.", flush=True)


def reopen(browser_type, launch):
    with tempfile.TemporaryDirectory(prefix="lacuna-e2e-") as profile:

        def session():
            ctx = browser_type.launch_persistent_context(
                profile,
                viewport={"width": 820, "height": 1024},
                reduced_motion="reduce",
                **launch,
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            return ctx, page

        ctx, page = session()
        nav(page, "classico")
        old = page.evaluate(STORE)
        old.pop("hub")
        old["lumi"]["name"] = "Lume"
        old["lessons"] = [
            {
                "concept_id": "N20",
                "session_id": "v1-old",
                "completed_at": "2026-01-10T11:15:00Z",
            }
        ]
        page.evaluate("(raw)=>localStorage.setItem('lacuna:v1',raw)", json.dumps(old))
        page.reload()
        nav(page, "classico")
        expect(page.locator(".knowledge-graph")).to_be_visible()
        assert page.evaluate(f"{STORE}.lessons[0].concept_id") == "N20"
        nav(page, "licao/mat-grupos")
        page.locator("[data-hub=lesson]").click()
        q = BANK[current_after_open(page)]
        value = q["validator"]
        page.locator("input[name=answer]").fill(value)
        page.locator("[data-hub=hint]").click()
        expect(page.locator(".hint-line")).to_have_count(1)
        ctx.close()
        ctx, page = session()
        nav(page, "painel")
        page.get_by_role("link", name="Continuar atividade", exact=True).click()
        expect(page.locator("input[name=answer]")).to_have_value(value)
        expect(page.locator(".hint-line")).to_have_count(1)
        page.route("**/api/hub/check", lambda route: route.abort())
        page.get_by_role("button", name="Conferir resposta").click()
        expect(page.locator("#hub-error")).not_to_be_empty()
        assert not page.evaluate(
            f"{STORE}.hub.events.some(x=>x.type==='practice_correct')"
        )
        page.unroute("**/api/hub/check")
        assert finish(page) == 3
        assert (
            page.evaluate(
                f"{STORE}.hub.events.filter(x=>x.type==='lesson_completed').length"
            )
            == 1
        )
        original = '{"broken":'
        page.evaluate("(raw)=>localStorage.setItem('lacuna:v1',raw)", original)
        page.reload()
        nav(page, "configuracoes")
        expect(page.locator("#storage-warning")).to_be_visible()
        expect(page.locator("[data-action=export-original]")).to_be_visible()
        assert page.evaluate("localStorage.getItem('lacuna:v1')") == original
        ctx.close()
        print(
            "Reabertura real, migração N20, pista, rascunho, falha HTTP e preservação do original aprovados.",
            flush=True,
        )


def current_after_open(page):
    page.wait_for_url("**/#/atividade/*")
    page.locator("#hub-answer").wait_for()
    return current(page)


try:
    start()
    with sync_playwright() as p:
        kw = {}
        if os.getenv("LACUNA_BROWSER_EXE"):
            kw["executable_path"] = os.environ["LACUNA_BROWSER_EXE"]
        if os.getenv("LACUNA_BROWSER_ARGS"):
            kw["args"] = shlex.split(os.environ["LACUNA_BROWSER_ARGS"])
        if args.pulse and args.browser == "chromium":
            kw.setdefault("args", []).append("--enable-automation")
        if args.reopen:
            reopen(getattr(p, args.browser), kw)
            assert not errors, errors
            sys.exit(0)
        browser = getattr(p, args.browser).launch(**kw)
        page = browser.new_page(
            viewport=dict(width=args.width, height=args.height), reduced_motion="reduce", has_touch=args.pulse
        )
        page.set_default_timeout(7000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        if args.pulse:
            if args.browser == "chromium":
                session = browser.new_browser_cdp_session()
                flags = session.send("Browser.getBrowserCommandLine")["arguments"]
                session.detach()
                assert "--autoplay-policy=no-user-gesture-required" not in flags
                for blocked in (False, True):
                    camera_preference(browser, blocked)
                metronome_drill(browser)
                first_air_hit(browser)
            pulse_drill(page)
        elif args.resume:
            resume_after_completion(page)
        elif args.audit:
            screens(page)
        elif args.sweep:
            sweep(page)
        else:
            for equivalent in ("3/6", "1/2"):
                ribbon_practice(browser, equivalent)
            journey(page)
        assert not errors, errors
        browser.close()
finally:
    server.terminate()
    server.wait()
