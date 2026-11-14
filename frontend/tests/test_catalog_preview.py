"""Synthetic source projection checks; no workbook, database or credentials."""
import unittest
from frontend.tools.build_catalog_preview import extract


class SourceCatalogTests(unittest.TestCase):
    def test_unique_codes_historical_prices_and_safe_projection(self):
        rows = [
            ('private-invoice','A','First product',1,None,0,'private-customer','UK'),
            ('private-invoice','A','Priced description',1,None,2.55,'private-customer','France'),
            ('private-invoice','A','Later price',1,None,9.99,'private-customer','Germany'),
            ('private-invoice','B',None,1,None,-1,'private-customer','UK'),
        ]
        products, count = extract(rows)
        self.assertEqual(count,4)
        self.assertEqual(len(products),2)
        self.assertEqual(products[0]['current_price'],'2.55')
        self.assertEqual(products[0]['source_row_number'],3)
        self.assertEqual(products[0]['description'],'Priced description')
        self.assertIsNone(products[1]['current_price'])
        self.assertEqual(products[1]['price_basis'],'unavailable')
        self.assertTrue(all(row['origin_country'] is None for row in products))
        self.assertNotIn('private-',str(products))
        self.assertNotIn('France',str(products))

    def test_missing_and_nonfinite_prices_do_not_remove_products_or_invent_zero(self):
        rows=[(None,str(i),None,1,None,value,None,None) for i,value in enumerate([None,'NaN','Infinity','invalid',0])]
        products,_=extract(rows)
        self.assertEqual(len(products),5)
        self.assertTrue(all(row['current_price'] is None for row in products))

    def test_fractional_penny_source_value_is_not_rounded_to_zero(self):
        products,_=extract([(None,'PADS','Source product',1,None,0.001,None,None)])
        self.assertEqual(products[0]['current_price'],'0.001')


if __name__=='__main__':unittest.main()
