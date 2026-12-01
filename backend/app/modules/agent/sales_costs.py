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


def edited_line_details(items, previous):
    """Carry a matched sale line's internal costs through a price or quantity edit."""
    def name(line):
        return str(line.get('name') or line.get('description') or line.get('product_name') or '').strip().casefold()
    result=[]
    for item in items:
        prior=None
        for key, value in [('id',item.get('id') or item.get('line_id')),('product_id',item.get('product_id')),('name',name(item))]:
            if value in (None,''): continue
            matches=[line for line in previous if (name(line) if key=='name' else line.get(key))==value]
            if len(matches)==1:
                prior=matches[0];break
        if prior is None and len(items)==len(previous)==1:
            prior=previous[0]
        prior=prior or {}
        details={key:prior[key] for key in ('id','product_id','vendor_id','supplier_link','supplier_due_date','supplier_bill_id','cost_known') if key in prior}
        for key in ('unit_cost','cost_of_sales','unit_cost_of_sales'):
            if prior.get(key) not in (None,''):
                details['unit_cost']=prior[key];break
        merged={**details,**item}
        if merged.get('unit_cost') not in (None,''):
            value=float(merged['unit_cost'])
            if not math.isfinite(value) or value<0: raise ValueError('Delivery cost must be zero or more.')
            merged.update(unit_cost=value,cost_known=True)
        if item.get('supplier_link') in ('none','later'):
            merged.pop('vendor_id',None)
            merged.pop('supplier_bill_id',None)
        result.append(merged)
    return result
