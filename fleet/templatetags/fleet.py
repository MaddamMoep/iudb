from django import template

register = template.Library()


@register.filter
def flight_time(duration):
    """Hours and minutes, rounded up: "2 h 10 min"."""
    minutes = -(-int(duration.total_seconds()) // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"
