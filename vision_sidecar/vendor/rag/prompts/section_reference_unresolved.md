Section references: the question contains numbered text that may name a document section. It could not be given as one whole section of the documents:
{% for item in references %}
- "{{ item.reference }}": {% if item.status == "no_match" %}no heading with this number and title exists in the documents{% elif item.status == "ambiguous" %}several sections match ({{ item.candidates | join("; ") }}){% elif item.status == "over_budget" %}the section is too long to include whole; only parts of it are in the evidence{% elif item.status == "incomplete" %}only part of the section could be included in the evidence{% elif item.status == "error" %}the documents could not be read to locate it{% else %}its boundaries could not be determined from the document structure{% endif %}

{% endfor %}
If the question does refer to a numbered section, begin the answer by saying plainly that this section could not be provided as a whole, with the reason above, and then answer from the evidence that is available without presenting it as that complete section. If the number is not a section reference (a quantity, a dose, a date), ignore this note.
