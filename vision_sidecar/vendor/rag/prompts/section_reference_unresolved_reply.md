{% for item in references %}
The section "{{ item.reference }}" could not be provided: {% if item.status == "no_match" %}no heading with this number and title exists in the documents.{% elif item.status == "ambiguous" %}several sections match ({{ item.candidates | join("; ") }}).{% elif item.status == "error" %}the documents could not be read to locate it.{% else %}its boundaries could not be determined from the document structure.{% endif %}

{% endfor %}
