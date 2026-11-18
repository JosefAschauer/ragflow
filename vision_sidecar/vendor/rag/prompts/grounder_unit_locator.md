[Section unit {{ unit_id }}{% if title %} | {{ title }}{% endif %}{% if number %} ({{ number }}){% endif %}{% if pages %} | pages {{ pages }}{% endif %}]
{% for block in blocks %}

[Region {{ block.region }}{% if block.text_only %} | text-only{% elif block.page is not none %} | page {{ block.page }}{% endif %}]
{{ block.text }}
{% endfor %}
