import base64
from io import BytesIO

import barcode
import qrcode
from barcode.writer import SVGWriter
from qrcode.image.svg import SvgPathImage


def _data_uri(image_bytes, image_type):
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{image_type};base64,{encoded}"


def barcode_data_uri(value):
    if not value or len(value) > 50:
        raise ValueError("A copy barcode must contain 1 to 50 characters.")
    if any(not 32 <= ord(character) <= 126 for character in value):
        raise ValueError(
            "This copy identifier contains characters Code 128 cannot encode."
        )

    barcode_class = barcode.get_barcode_class("code128")
    image = BytesIO()
    barcode_class(value, writer=SVGWriter()).write(
        image,
        options={
            "module_width": 0.25,
            "module_height": 12,
            "quiet_zone": 2,
            "font_size": 9,
            "text_distance": 2,
            "write_text": True,
        },
    )
    return _data_uri(image.getvalue(), "image/svg+xml")


def copy_qr_data_uri(value):
    if not value or len(value) > 50:
        raise ValueError("A copy barcode must contain 1 to 50 characters.")

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=2,
    )
    qr.add_data(f"uims-library-copy:{value}")
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    buffer = BytesIO()
    image.save(buffer)
    return _data_uri(buffer.getvalue(), "image/svg+xml")
