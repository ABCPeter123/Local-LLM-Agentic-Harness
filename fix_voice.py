with open('jarvis.py', 'r') as f:
    lines = f.readlines()

# Lines are 0-indexed, so line 182 is index 181
lines[181] = '        say("You>",command)\n'
lines[182] = '        print("You>",command,flush=True)\n'

with open('jarvis.py', 'w') as f:
    f.writelines(lines)

print("File updated successfully")
