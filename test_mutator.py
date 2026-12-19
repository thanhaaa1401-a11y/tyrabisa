import os, hashlib, random
from PIL import Image, ImageEnhance

def get_file_md5(filepath):
    with open(filepath, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()

# Find an existing image in template_images
found_img = None
for root, dirs, files in os.walk("template_images"):
    for f in files:
        if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
            found_img = os.path.join(root, f)
            break
    if found_img:
        break

print("Found sample image:", found_img)
if found_img:
    orig_md5 = get_file_md5(found_img)
    orig_size = os.path.getsize(found_img)
    orig_im = Image.open(found_img)
    orig_dims = orig_im.size
    print(f"Original: {orig_dims} | Size: {orig_size} bytes | MD5: {orig_md5}")

    # Mutate
    # 1. Strip EXIF by re-creating image
    im = Image.new(orig_im.mode, orig_im.size)
    im.paste(orig_im)
    
    # 2. Crop 1%
    w, h = orig_dims
    dx = max(2, int(w * random.uniform(0.005, 0.015)))
    dy = max(2, int(h * random.uniform(0.005, 0.015)))
    im = im.crop((dx, dy, w - dx, h - dy))
    
    # 3. Micro color jitter (0.99 to 1.01)
    enhancer = ImageEnhance.Brightness(im)
    im = enhancer.enhance(random.uniform(0.99, 1.01))
    
    # 4. Save
    os.makedirs("scratch_mutated", exist_ok=True)
    out_path = "scratch_mutated/test_mutated.jpg"
    im.save(out_path, "JPEG", quality=random.randint(93, 96))
    
    new_md5 = get_file_md5(out_path)
    new_dims = im.size
    new_size = os.path.getsize(out_path)
    print(f"Mutated : {new_dims} | Size: {new_size} bytes | MD5: {new_md5}")
    print(f"MD5 changed: {orig_md5 != new_md5} | Dimensions changed: {orig_dims != new_dims}")
