"""Reproduce still-image tool settings with the released scitex-cv package."""

import subprocess
import sys

import pytest

from tests.apps.onboarding_browser import local_signup_page


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("operation", ["crop", "resize"])
def test_export_cv_recipe(live_server, tmp_path, operation, width):
    np = pytest.importorskip("numpy")
    cv = pytest.importorskip("scitex_cv")
    image = np.arange(12 * 16 * 4, dtype=np.uint8).reshape(12, 16, 4)
    source = cv.save(image, tmp_path / "画像.png")
    output = tmp_path / "result.png"
    slug = "crop-images" if operation == "crop" else "resize-image"
    with local_signup_page(
        live_server, service_workers="block", viewport={"width": width, "height": 840}
    ) as page:
        page.goto(
            live_server.url + f"/apps/tools/{slug}/", wait_until="domcontentloaded"
        )
        page.set_default_timeout(5000)
        page.locator("#fileInput").set_input_files(source)
        if operation == "crop":
            page.locator("#cropBtn:enabled").wait_for()
            for key, value in zip("XYWH", ("1", "2", "8", "5"), strict=True):
                page.locator("#crop" + key).fill(value)
            page.locator("#cropBtn").click()
            expected = image[2:7, 1:9]
        else:
            page.locator("#widthInput").wait_for()
            page.locator("#aspectCheck").uncheck()
            page.locator("#widthInput").fill("8")
            page.locator("#heightInput").fill("5")
            expected = cv.resize(image, size=(8, 5))
        page.locator("#cv-recipe summary").click()
        with page.expect_download() as saved:
            page.locator("#cv-download").click()
        script = tmp_path / f"{operation}.py"
        saved.value.save_as(script)
        page.locator("#resetBtn").click()
        assert not page.locator("#cv-recipe").is_visible()

    assert source.name not in script.read_text()
    command = [sys.executable, "-I", str(script), str(source), str(output)]
    subprocess.run(command, check=True, timeout=15)
    assert np.array_equal(cv.load(output, alpha=True), expected)
    command[-1] = str(source)
    assert subprocess.run(command, timeout=15).returncode != 0
    assert np.array_equal(cv.load(source, alpha=True), image)
