# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

import datetime
from PyQt6 import QtWidgets

from.helpers import Message
from .select_items import DialogSelectItems  
from .GUI.ui_link_coded import Ui_Dialog_link_coded


class SelectLinkedCodedSegment():
    """ FInd and edit or delete selected Linked coded Segment. """

    sql = '-- Linked text to text coded items.\n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, fromtext.seltext, fromcodename.name, reltype, relstrength, \n\
    tosource.name, totext.seltext, tocodename.name, coded_links.memo FROM \n\
    coded_links join code_text as fromtext on fromid=fromtext.ctid \n\
    join code_text as totext on toid=totext.ctid \n\
    join code_name as fromcodename on fromcodename.cid=fromtext.cid \n\
    join source as fromsource on fromtext.fid=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=totext.cid \n\
    join source as tosource on totext.fid=tosource.id \n\
    where coded_links.fromtype = \'ctid\' and coded_links.totype = \'ctid\' \n\
    union \n\
    -- Linked image to text coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, \
        concat("x",fromimage.x1," y",fromimage.y1," w",fromimage.width," h",fromimage.height), fromcodename.name, reltype, relstrength, \n\
    tosource.name, totext.seltext, tocodename.name, coded_links.memo FROM \n\
    coded_links join code_image as fromimage on fromid=fromimage.imid \n\
    join code_text as totext on toid=totext.ctid \n\
    join code_name as fromcodename on fromcodename.cid=fromimage.imid \n\
    join source as fromsource on fromimage.id=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=totext.cid \n\
    join source as tosource on totext.fid=tosource.id \n\
    where coded_links.fromtype = \'imid\' and coded_links.totype = \'ctid\' \n\
    union \n\
    -- Linked text to image coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, fromtext.seltext, fromcodename.name, reltype, relstrength,   \n\
    tosource.name, concat("x",toimage.x1," y",toimage.y1," w",toimage.width," h",toimage.height), tocodename.name, coded_links.memo FROM \n\
    coded_links join code_text as fromtext on fromid=fromtext.ctid \n\
    join code_image as toimage on toid=toimage.imid \n\
    join code_name as fromcodename on fromcodename.cid=fromtext.cid \n\
    join source as fromsource on fromtext.fid=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=toimage.cid \n\
    join source as tosource on toimage.id=tosource.id \n\
    where coded_links.fromtype = \'ctid\' and coded_links.totype = \'imid\' \n\
    union \n\
    -- Linked image to image coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, concat("x",fromimage.x1," y",fromimage.y1," w",fromimage.width," h",fromimage.height) as "from_detail", \
        fromcodename.name, reltype, relstrength, \n\
    tosource.name,concat("x",toimage.x1," y",toimage.y1," w",toimage.width," h",toimage.height), tocodename.name, coded_links.memo FROM \n\
    coded_links join code_image as fromimage on fromid=fromimage.imid \n\
    join code_image as toimage on toid=toimage.imid \n\
    join code_name as fromcodename on fromcodename.cid=fromimage.cid \n\
    join source as fromsource on fromimage.id=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=toimage.cid \n\
    join source as tosource on toimage.id=tosource.id \n\
    where coded_links.fromtype = \'imid\' and coded_links.totype = \'imid\' \n\
    order by fromcodename.name, tocodename.name'

    def __init__(self, app, prepped_item=None):
        """ 
        Args:
            app : class containing app details such as database connection
            prepared_item : None or a disctionary of a linked item
        """

        self.app = app
        cur = self.app.conn.cursor()
        cur.execute(self.sql)
        result = cur.fetchall()
        linked_coded = []
        linked_item = None
        keys = 'fromtype','fromid', 'totype','toid', 'from_file', 'from_detail', 'from_codename', 'reltype', 'relstrength', 'to_file', 'to_detail', 'to_codename', 'memo'
        for row in result:
            item = dict(zip(keys, row))
            item['name'] = f"≡ {item['from_detail'][:300]}\n▆ {item['from_codename']} ❒ {item['from_file']}\n→→→\n≡ {item['to_detail'][:300]}\n▆ {item['to_codename']}  ❒ {item['to_file']}\n⚑ {item['memo']}\n"
            linked_coded.append(item)
            if prepped_item and prepped_item['fromtype'] == item['fromtype'] and prepped_item['fromid'] == item['fromid'] and prepped_item['totype'] == item['totype'] and prepped_item['toid'] == item['toid']:
                linked_item = item
                break
        
        if linked_item is None:
            ui = DialogSelectItems(self.app, linked_coded, _("Select linked item"), "single")
            ui.setMinimumSize(700, 600)
            ok = ui.exec()
            if not ok:
                return
            linked_item = ui.get_selected()
            if not linked_item:
                return            
        
        cur = self.app.conn.cursor()
        # Get existing reltypes, add to tooltip
        cur.execute("select distinct reltype from coded_links order by reltype")
        reltypes = [row[0] for row in cur.fetchall()]
        tooltip = ", ".join(reltypes)
        dialog = QtWidgets.QDialog()
        ui_link = Ui_Dialog_link_coded()
        ui_link.setupUi(dialog)
        ui_link.label.setToolTip(linked_item['name'])
        ui_link.lineEdit_reltype.setToolTip(tooltip)
        ui_link.label_3.setToolTip(linked_item['name'])
        ui_link.lineEdit_reltype.setText(linked_item['reltype'])
        ui_link.horizontalSlider.setValue(int(linked_item['relstrength'] * 10))
        ui_link.textEdit.setText(linked_item['memo'])
        # Fill widgets
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        # Get data
        reltype = ui_link.lineEdit_reltype.text()
        relstrength = ui_link.horizontalSlider.value() / 10
        memo = ui_link.textEdit.toPlainText()
        if ui_link.checkBox.isChecked():
            cur.execute("delete from coded_links where fromtype=? and fromid=? and totype=? and toid=?", 
                        [linked_item['fromtype'],linked_item['fromid'],linked_item['totype'],linked_item['toid']])
            self.app.conn.commit()
            Message(self.app, _("Link deleted"), linked_item['name']).exec()
            return
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("update coded_links set reltype=?,relstrength=?,memo=?,date=? where fromtype=? and fromid=? and totype=? and toid=?", 
                                [reltype, relstrength, memo, now_date, linked_item['fromtype'],linked_item['fromid'],linked_item['totype'],linked_item['toid']])
        self.app.conn.commit()
        msg = f"{linked_item['name']}\nChanged:\n{reltype}\n⇆{relstrength}\n⚑{memo}"
        Message(self.app, _("Link updated"), msg).exec()