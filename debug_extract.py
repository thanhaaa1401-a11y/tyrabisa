with open('scratch_tyra_assistant.html') as f:
    html = f.read()

idx = html.find('apartmentandhouseforrent')
print(repr(html[idx-120:idx+150]))
