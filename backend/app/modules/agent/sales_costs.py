"""Invoice delivery costs and supplier choices, shared by chat and workflow intake."""
import math
import re


def cost_fields(items, data, answers=None):
    answers = answers or {}
    vendors = {str(v['id']):v for v in (data.get('catalogue') or {}).get('vendors') or []
               if v.get('id') and not v.get('archived') and v.get('active') is not False}
    fields=[]
    for index,item in enumerate(items):
        label=item.get('name') or f'Item {index+1}'
        cost=answers.get(f'unit_cost_{index}',item.get('unit_cost') if item.get('cost_known', 'unit_cost' in item) else None)
        valid=False
        try:
            valid=cost not in (None,'') and math.isfinite(float(cost)) and float(cost)>=0
        except (ValueError,TypeError):
            pass
        if valid:
            item.update(unit_cost=float(cost),cost_known=True)
        else:
            fields.append({'key':f'unit_cost_{index}','label':f'Cost of sales per unit for {label}','type':'number','required':True,
                           'hint':'Your direct cost for one unit. Enter 0 only if there is no direct cost.'})
        supplier=answers.get(f'vendor_{index}',item.get('vendor_id') or item.get('supplier_link'))
        if valid and float(cost)==0:
            item.pop('vendor_id',None)
            item['supplier_link']='none'
            continue
        if supplier in ('none','later'):
            item.pop('vendor_id',None)
            item['supplier_link']=supplier
            continue
        if not supplier or str(supplier) not in vendors:
            fields.append({'key':f'vendor_{index}','label':f'Supplier for {label}','type':'choice','required':True,
                           'options':[{'value':key,'label':v.get('name') or v.get('vendor_name') or 'Supplier'} for key,v in vendors.items()]
                           +[{'value':'none','label':'Own costs — no supplier bill'},{'value':'later','label':"I'll link a supplier later"}]})
            continue
        item['vendor_id']=str(supplier)
        vendor=vendors[str(supplier)]
        due=answers.get(f'supplier_due_{index}',item.get('supplier_due_date'))
        terms=str(vendor.get('payment_terms',vendor.get('payment_terms_days','')))
        if due:
            from datetime import date
            try:
                date.fromisoformat(str(due))
                item['supplier_due_date']=str(due)
            except ValueError:
                due=None
        if not due and not (re.search(r'\d+',terms) or re.search(r'cash|immediate|on receipt',terms,re.I)):
            fields.append({'key':f'supplier_due_{index}','label':f'Supplier payment due date for {label}','type':'date','required':True})
    return fields
