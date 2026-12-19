import re, json

with open('scratch_tyra_assistant.html') as f:
    html = f.read()

# Pattern matching inside RSC JSON
matches = re.findall(r'\"name\":\\\"([^\\\"]+)\\\",\"url\":\\\"([^\\\"]+)\\\"', html)
print('Matches found:', len(matches))
for i, m in enumerate(matches):
    print(f'{i}: {m[0]} -> {m[1]}')
