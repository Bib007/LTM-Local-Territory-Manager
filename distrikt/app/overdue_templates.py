"""Validation shared by saved reminder templates and backup inspection."""

def validate_overdue_templates(data):
    result={}
    def valid_template_text(value,limit):
        return isinstance(value,str) and bool(value.strip()) and len(value)<=limit and not any((ord(char)<32 and char not in '\n\t') or ord(char)==127 for char in value)
    if 'overdue_message_row_template' in data:
        row=data['overdue_message_row_template']
        if not valid_template_text(row,1000):raise ValueError('Ugyldig kortskabelon.')
        result['overdue_message_row_template']=row
    if 'overdue_message_templates' in data:
        extra=data['overdue_message_templates']
        if not isinstance(extra,list) or len(extra)>9:raise ValueError('Der kan højst gemmes ti beskedskabeloner.')
        seen=set()
        for item in extra:
            if not isinstance(item,dict) or set(item)!={'name','body','row'} or not valid_template_text(item['name'],80) or '\n' in item['name'] or '\t' in item['name'] or not valid_template_text(item['body'],3000) or '{kort}' not in item['body'] or not valid_template_text(item['row'],1000):raise ValueError('Ugyldig beskedskabelon.')
            key=item['name'].strip().casefold()
            if key in seen:raise ValueError('Skabelonnavne skal være forskellige.')
            seen.add(key)
        result['overdue_message_templates']=[{'name':item['name'].strip(),'body':item['body'],'row':item['row']} for item in extra]
    return result
