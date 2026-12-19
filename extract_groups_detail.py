import re, json

with open('scratch_tyra_assistant.html') as f:
    html = f.read()

# Replace multiple backslashes
clean = html.replace('\\"', '"').replace('\\\\', '\\')
matches = re.findall(r'\{"id":"([^"]+)","group_key":"([^"]+)","name":"([^"]+)","url":"([^"]+)"(?:,"fb_id":"([^"]+)"|)', clean)
print("Matches found:", len(matches))
groups_info = []
for idx, m in enumerate(matches):
    gid, gkey, gname, gurl, gfb_id = m
    groups_info.append({
        "index": idx,
        "name": gname,
        "url": gurl,
        "fb_id": gfb_id,
        "key": gkey
    })
    print(f"[{idx}] {gname} -> {gurl} (fb_id: {gfb_id})")

with open("groups_detail.json", "w", encoding="utf-8") as f:
    json.dump(groups_info, f, ensure_ascii=False, indent=2)
print("Saved to groups_detail.json!")
