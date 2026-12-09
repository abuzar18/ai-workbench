EXAMPLE 1 - task: "Write a short Roman Urdu buying guide from these results and save it as exports/mouse_guide.md"
(data given: Redragon M711 Cobra - PMW3326 - Rs 4,700 [gearcore.pk]; Logitech G102 - 8000 DPI - Rs 4,400 [daraz.pk]; weight not found)
call write_file(path="exports/mouse_guide.md", content="# Budget gaming mouse guide\n\n## 1. Logitech G102 - Rs 4,400 (daraz.pk)\n...\n**Weight:** not found\n...")
call lint_text(text="...")  -> fix what it flags
answer: "Guide save ho gaya: exports/mouse_guide.md. Weight kisi source mein nahi mila, guide mein 'not found' likha hai."
(every number comes from the given data with its source; gaps are written as 'not found'; the file is ALWAYS written)
