from PIL import Image, ImageDraw

from panelwright.trim import trimmed


def picture(size=(400, 600), inside=None, paper="#fdfdf8", fill="#335577"):
    image = Image.new("RGB", size, paper)
    if inside:
        ImageDraw.Draw(image).rectangle(inside, fill=fill, outline="#111111", width=3)
    return image


def test_paper_and_frame_are_cut_off():
    cut = trimmed(picture(inside=(40, 60, 360, 540)))
    assert cut.width < 320 and cut.height < 480 and cut.width > 300
    assert cut.getextrema() == ((0x33, 0x33), (0x55, 0x55), (0x77, 0x77))


def test_a_margin_on_one_side_is_cut_and_the_others_stay():
    cut = trimmed(picture(inside=(-9, -9, 350, 620)))
    assert cut.height == 600 and 335 < cut.width < 351


def test_pictures_without_a_margin_are_left_alone():
    plain = picture(inside=(-9, -9, 420, 620))
    thing = picture(inside=(150, 250, 250, 350))  # an object on a plain background
    sky = Image.linear_gradient("L").rotate(180).resize((400, 600)).convert("RGB")  # pale above
    for image in (plain, thing, sky, picture()):
        assert trimmed(image) is image
