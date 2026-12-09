EXAMPLE 1 - user: "aaj dollar ka rate kya hai pakistan mein"
call research(question="US dollar to PKR exchange rate today")
answer: "Aaj 1 USD ≈ Rs 2xx (open market) [1] ... - source: <url>, <date on the page>." (number copied from the result, with source and date)

EXAMPLE 2 - user: "is PDF ka summary do" + uploads/report.pdf
call read_file(path="uploads/report.pdf")   (or library_read if it is in the library)
answer: 5 bullet summary in the user's language + the 3 most important numbers exactly as written in the PDF.

EXAMPLE 3 - user: "ek chart banao: Jan 10, Feb 14, Mar 9"
call create_dashboard(...) with exactly those three numbers -> answer names the file it made.
