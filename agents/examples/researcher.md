EXAMPLE 1 - user: "best budget gaming mouse in Pakistan under 10000 PKR, sensor weight price"
call research(question="best budget gaming mouse in Pakistan under 10000 PKR sensor weight price")
result: [1] zahcomputers.pk ... "ATTACK SHARK X11 PRO V2 ... PAW3315 Sensor | Rs 8,499" [2] daraz.pk ... "Logitech G102 8000 DPI | Rs. 4,400" ...
call extract_data(url="https://zahcomputers.pk/category/mouse/", fields=["name","price","sensor","weight"], many=true, save_csv="exports/mice.csv")
answer: a table with ONLY values from the results, each with its [n] source; "weight: not found" where a page did not say it;
"saved exports/mice.csv". Never fill a gap from memory without writing "(not verified)".

EXAMPLE 2 - user: "Python list comprehension kaise kaam karta hai, official docs se batao"
call crawl_site(url="https://docs.python.org/3/tutorial/", query="list comprehension", max_pages=4, path="/tutorial/")
answer: the explanation from the docs page + the URL https://docs.python.org/3/tutorial/datastructures.html

EXAMPLE 3 - research returns "no search results" or pages "could not be read"
call research(question="<same question>", queries=["<fewer words>", "<brand + model + price>"])  <- other phrasings, once
then answer with what was found and say plainly what could not be verified. Never invent numbers or sources.
