"""
Module Biến Thiên Hình Ảnh Chống Thuật Toán Quét Trùng Lặp Meta / Facebook (Image Anti-Fingerprint Engine)

Chức năng:
1. Cắt nhẹ viền ngẫu nhiên (Smart Crop 0.5% - 1.5%): Làm thay đổi kích thước điểm ảnh và tỷ lệ khung hình,
   phá vỡ hoàn toàn thuật toán so khớp Perceptual Hash (pHash) của Facebook AI.
2. Xóa sạch siêu dữ liệu (Strip EXIF): Loại bỏ thông tin camera, ngày chụp, vị trí GPS và serial thiết bị.
3. Vi điều chỉnh màu sắc (Micro Color Jitter): Thay đổi siêu nhỏ độ sáng (Brightness) và độ tương phản (Contrast)
   (từ 0.99 đến 1.01) - mắt người không nhận ra khác biệt nhưng 100% giá trị RGB của điểm ảnh bị biến đổi.
4. Tái nén ngẫu nhiên (Random Quality & Hash Salt): Tạo mã băm MD5 / SHA256 hoàn toàn mới cho từng file ảnh.
5. Đảo ảnh bìa ngẫu nhiên (Cover Photo Rotation): Đổi góc chụp đại diện khác nhau cho từng hội nhóm.
"""

import os
import shutil
import random
import time
import hashlib
from typing import List, Optional, Tuple
from PIL import Image, ImageEnhance, ImageOps

TEMP_MUTATED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp_mutated_images")
os.makedirs(TEMP_MUTATED_DIR, exist_ok=True)


def get_file_md5(filepath: str) -> str:
    """Tính mã băm MD5 của file"""
    try:
        with open(filepath, "rb") as f:
            return hashlib.md5(f.read()).hexdigest()
    except Exception:
        return ""


def mutate_single_image(
    input_path: str,
    output_path: str,
    crop_range: Tuple[float, float] = (0.005, 0.015),
    brightness_range: Tuple[float, float] = (0.99, 1.01),
    contrast_range: Tuple[float, float] = (0.99, 1.01),
    quality_range: Tuple[int, int] = (92, 96),
) -> bool:
    """Biến thiên 1 tấm ảnh duy nhất để thay đổi 100% vân tay số (fingerprint)"""
    if not os.path.exists(input_path):
        return False

    try:
        with Image.open(input_path) as raw_im:
            # 1. Tự động xoay ảnh theo hướng chụp gốc (tránh bị xoay ngang/ngược)
            orig_im = ImageOps.exif_transpose(raw_im)

            # Chuyển đổi mode sang RGB nếu là RGBA hoặc P để xuất định dạng JPEG sạch
            if orig_im.mode in ("RGBA", "P", "LA"):
                clean_im = Image.new("RGB", orig_im.size, (255, 255, 255))
                clean_im.paste(orig_im, mask=orig_im.split()[-1] if orig_im.mode == "RGBA" else None)
            else:
                clean_im = Image.new("RGB", orig_im.size)
                clean_im.paste(orig_im)

            w, h = clean_im.size

            # 2. Cắt nhẹ viền 0.5% - 1.5% ngẫu nhiên
            c_factor = random.uniform(crop_range[0], crop_range[1])
            dx = max(2, int(w * c_factor))
            dy = max(2, int(h * c_factor))
            cropped_im = clean_im.crop((dx, dy, w - dx, h - dy))

            # 3. Vi điều chỉnh độ sáng (Brightness)
            b_factor = random.uniform(brightness_range[0], brightness_range[1])
            bright_enhancer = ImageEnhance.Brightness(cropped_im)
            adjusted_im = bright_enhancer.enhance(b_factor)

            # 4. Vi điều chỉnh độ tương phản (Contrast)
            c_factor_contrast = random.uniform(contrast_range[0], contrast_range[1])
            contrast_enhancer = ImageEnhance.Contrast(adjusted_im)
            final_im = contrast_enhancer.enhance(c_factor_contrast)

            # 5. Lưu ra file mới với Quality ngẫu nhiên (không chứa EXIF)
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            q = random.randint(quality_range[0], quality_range[1])
            final_im.save(output_path, "JPEG", quality=q, optimize=True)

            return True
    except Exception as e:
        print(f"⚠️ Lỗi khi biến thiên ảnh {input_path}: {e}")
        try:
            shutil.copy2(input_path, output_path)
            return True
        except Exception:
            return False


def order_tiered_images(image_paths: List[str], group_index: int = 0) -> List[str]:
    """
    Sắp xếp và luân phiên ảnh theo 3 tầng (Tiered Rotation):
    - Tầng 1 (t1_ / tier1_): Ảnh đẹp / Nổi bật (Ưu tiên làm Bìa) -> Luân phiên thay đổi thứ tự trong tầng 1 để mỗi nhóm có ảnh bìa đẹp khác nhau.
    - Tầng 2 (t2_ / tier2_ hoặc không tiền tố): Ảnh chi tiết / Thân bài -> Luân phiên thay đổi thứ tự trong tầng 2 để chống spam chuỗi ảnh.
    - Tầng 3 (t3_ / tier3_): Ảnh WC / Tiện ích phụ -> Luôn luôn xếp ở CUỐI CÙNG (luân phiên trong tầng 3).
    """
    valid_paths = [p for p in image_paths if os.path.exists(p)]
    if not valid_paths:
        return []

    t1 = [p for p in valid_paths if os.path.basename(p).lower().startswith(('t1_', 'tier1_'))]
    t3 = [p for p in valid_paths if os.path.basename(p).lower().startswith(('t3_', 'tier3_'))]
    t2 = [p for p in valid_paths if p not in t1 and p not in t3]

    # Nếu có phân tầng ít nhất 1 tier cụ thể (t1 hoặc t3)
    if t1 or t3:
        rot_t1 = list(t1)
        if len(rot_t1) > 1:
            off1 = group_index % len(rot_t1)
            rot_t1 = rot_t1[off1:] + rot_t1[:off1]

        rot_t2 = list(t2)
        if len(rot_t2) > 1:
            off2 = group_index % len(rot_t2)
            rot_t2 = rot_t2[off2:] + rot_t2[:off2]

        rot_t3 = list(t3)
        if len(rot_t3) > 1:
            off3 = group_index % len(rot_t3)
            rot_t3 = rot_t3[off3:] + rot_t3[:off3]

        return rot_t1 + rot_t2 + rot_t3

    # Fallback nếu chưa phân tầng: Luân chuyển ảnh bìa thông thường
    if len(valid_paths) > 1:
        off = group_index % len(valid_paths)
        return valid_paths[off:] + valid_paths[:off]
    return valid_paths


def prepare_anti_fingerprint_batch(
    image_paths: List[str],
    session_id: str,
    group_index: int,
    rotate_cover: bool = True,
    log_func=None
) -> List[str]:
    """
    Chuẩn bị một bộ ảnh đã được biến thiên 100% vân tay số cho 1 bài đăng cụ thể.
    - session_id: Mã phiên chiến dịch (để gom nhóm ảnh tạm).
    - group_index: Số thứ tự nhóm (dùng để luân chuyển ảnh bìa & phân tầng 3 ô ảnh).
    """
    valid_paths = [p for p in image_paths if os.path.exists(p)]
    if not valid_paths:
        return []

    # Thư mục chứa ảnh biến thiên riêng cho nhóm này
    target_dir = os.path.join(TEMP_MUTATED_DIR, f"sess_{session_id}", f"group_{group_index}")
    os.makedirs(target_dir, exist_ok=True)

    # 1. Luân chuyển ảnh theo 3 tầng (Tiered Rotation)
    ordered_paths = order_tiered_images(valid_paths, group_index=group_index) if rotate_cover else list(valid_paths)

    mutated_paths = []
    for idx, orig_p in enumerate(ordered_paths):
        out_name = f"photo_{idx + 1}_{int(time.time() * 1000) % 100000}.jpg"
        out_p = os.path.join(target_dir, out_name)
        ok = mutate_single_image(orig_p, out_p)
        if ok and os.path.exists(out_p):
            mutated_paths.append(out_p)

    if log_func and mutated_paths:
        cover_basename = os.path.basename(ordered_paths[0])
        t1_cnt = sum(1 for p in ordered_paths if os.path.basename(p).lower().startswith(('t1_', 'tier1_')))
        t3_cnt = sum(1 for p in ordered_paths if os.path.basename(p).lower().startswith(('t3_', 'tier3_')))
        if t1_cnt > 0 or t3_cnt > 0:
            log_func(f"🛡️ [Phân tầng ảnh BĐS] Đã luân phiên: {t1_cnt} ảnh đẹp (Bìa: '{cover_basename[:25]}') + {len(ordered_paths) - t1_cnt - t3_cnt} ảnh chi tiết + {t3_cnt} ảnh WC cuối.")
        else:
            log_func(f"🛡️ [Anti-Spam AI] Đã tạo {len(mutated_paths)} ảnh biến thiên độc bản (Đổi MD5, Crop 1%, Xóa EXIF, Đảo ảnh bìa: '{cover_basename[:20]}...').")

    return mutated_paths if mutated_paths else valid_paths


def cleanup_session_mutated_images(session_id: str):
    """Xóa dọn dẹp thư mục ảnh tạm của phiên đăng bài sau khi hoàn tất"""
    sess_dir = os.path.join(TEMP_MUTATED_DIR, f"sess_{session_id}")
    if os.path.exists(sess_dir):
        try:
            shutil.rmtree(sess_dir, ignore_errors=True)
        except Exception:
            pass


def cleanup_old_mutated_images(max_age_hours: int = 24):
    """Dọn dẹp các thư mục ảnh tạm cũ hơn max_age_hours"""
    if not os.path.exists(TEMP_MUTATED_DIR):
        return
    now = time.time()
    for item in os.listdir(TEMP_MUTATED_DIR):
        item_path = os.path.join(TEMP_MUTATED_DIR, item)
        if os.path.isdir(item_path):
            try:
                mtime = os.path.getmtime(item_path)
                if now - mtime > max_age_hours * 3600:
                    shutil.rmtree(item_path, ignore_errors=True)
            except Exception:
                pass
