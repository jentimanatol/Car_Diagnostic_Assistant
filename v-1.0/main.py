import sys, time, csv, sqlite3, queue, threading, math
from pathlib import Path
from collections import deque
from datetime import datetime, timezone
import obd
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QComboBox,QLineEdit,QTabWidget,QTableWidget,QTableWidgetItem,QPlainTextEdit,QFileDialog,QHeaderView)
import pyqtgraph as pg

FAST = ['RPM','SPEED','COOLANT_TEMP','CONTROL_MODULE_VOLTAGE','ENGINE_LOAD','MAF','SHORT_FUEL_TRIM_1','LONG_FUEL_TRIM_1','INTAKE_TEMP','THROTTLE_POS','TIMING_ADVANCE']
ROOT=Path(__file__).resolve().parent

def stamp(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def decode(value):
    if hasattr(value,'magnitude'):
        return float(value.magnitude), str(value.units)
    if isinstance(value,(int,float)): return float(value),''
    if hasattr(value,'MIL'):
        return str({k:str(v) for k,v in vars(value).items()}),''
    return str(value),''

class Worker(threading.Thread):
    def __init__(self,port,out,stop,requests,demo):
        super().__init__(daemon=True); self.port=port; self.out=out; self.stop=stop; self.requests=requests; self.demo=demo
    def emit(self,*args): self.out.put(args)
    def run(self):
        conn=None
        try:
            if self.demo:
                names=FAST; self.emit('connected','DEMO — simulated data',names)
            else:
                conn=obd.OBD(portstr=self.port or None, fast=False, timeout=0.5)
                if not conn.is_connected(): raise RuntimeError('No vehicle connection. Check ignition, USB and COM port.')
                cmds={c.name:c for c in conn.supported_commands if c.command.startswith(b'01') and not c.name.startswith('PIDS_')}
                names=sorted(cmds); self.emit('connected',f'{conn.port_name()} | {conn.protocol_name()}',names)
            slow= [n for n in names if n not in FAST]; i=0; start=time.monotonic()
            while not self.stop.is_set():
                while not self.requests.empty():
                    request=self.requests.get_nowait()
                    if request=='codes':
                        lines=[]
                        for mode,label in [(3,'Stored'),(7,'Pending'),(10,'Permanent')]:
                            if self.demo: lines.append(f'{label}: DEMO — no simulated codes'); continue
                            try:
                                cmd=obd.commands[mode][0]
                                if cmd is None: lines.append(f'{label}: unavailable in library'); continue
                                r=conn.query(cmd,force=True)
                                lines.append(f'{label}: '+('No response / unsupported' if r.is_null() else str(r.value) if r.value else 'No codes returned'))
                            except Exception as e: lines.append(f'{label}: unavailable ({e})')
                        self.emit('codes','\n'.join(lines))
                batch=[n for n in FAST if n in names]
                if slow: batch.append(slow[i%len(slow)]); i+=1
                for n in batch:
                    if self.stop.is_set(): break
                    try:
                        if self.demo:
                            t=time.monotonic()-start
                            values={'RPM':(750+40*math.sin(t),'rpm'),'SPEED':(0,'km/h'),'COOLANT_TEMP':(86,'°C'),'CONTROL_MODULE_VOLTAGE':(13.7,'V'),'ENGINE_LOAD':(31,'percent'),'MAF':(2.2,'g/s'),'SHORT_FUEL_TRIM_1':(-3+math.sin(t),'percent'),'LONG_FUEL_TRIM_1':(-6.25,'percent'),'INTAKE_TEMP':(38,'°C'),'THROTTLE_POS':(16.8,'percent'),'TIMING_ADVANCE':(8.5,'degree')}
                            val,unit=values[n]
                        else:
                            r=conn.query(cmds[n]);
                            if r.is_null(): self.emit('missing',n); continue
                            val,unit=decode(r.value)
                        self.emit('sample',stamp(),n,val,unit)
                    except Exception as e: self.emit('error',f'{n}: {e}')
                self.stop.wait(0.3)
        except Exception as e: self.emit('error',str(e))
        finally:
            if conn:
                try: conn.close()
                except Exception: pass
            self.emit('disconnected')

class Window(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('Toyota Diagnostic Assistant | Corolla 2016'); self.resize(1150,780)
        self.out=queue.Queue(); self.worker=None; self.latest={}; self.history={}; self.rows={}; self.cards={}; self.record=None; self.db=None; self.session=None; self.origin=time.monotonic(); self.demo=False
        root=QWidget(); self.setCentralWidget(root); layout=QVBoxLayout(root)
        bar=QHBoxLayout(); layout.addLayout(bar); self.port=QLineEdit('COM3'); self.port.setPlaceholderText('COM port or blank for auto'); bar.addWidget(QLabel('Serial port')); bar.addWidget(self.port)
        self.mode=QComboBox(); self.mode.addItems(['Vehicle','Demo (simulated)']); bar.addWidget(self.mode)
        self.connect_btn=QPushButton('Connect'); self.connect_btn.clicked.connect(self.connect_car); bar.addWidget(self.connect_btn)
        self.disconnect_btn=QPushButton('Disconnect'); self.disconnect_btn.clicked.connect(self.disconnect_car); self.disconnect_btn.setEnabled(False); bar.addWidget(self.disconnect_btn)
        self.status=QLabel('Disconnected'); layout.addWidget(self.status)
        tabs=QTabWidget(); layout.addWidget(tabs)
        dash=QWidget(); grid=QGridLayout(dash); tabs.addTab(dash,'Dashboard')
        for i,n in enumerate(FAST):
            card=QLabel(n.replace('_',' ')+'\n—'); card.setMinimumHeight(100); card.setStyleSheet('background:#183047;color:#e5f1ff;padding:15px;border-radius:8px;font-size:17px;'); grid.addWidget(card,i//3,i%3); self.cards[n]=card
        graph=QWidget(); gl=QVBoxLayout(graph); tabs.addTab(graph,'Live graphs'); self.selector=QComboBox(); self.selector.addItems(FAST); gl.addWidget(self.selector); self.plot=pg.PlotWidget(); self.plot.setLabel('bottom','Elapsed time','s'); self.plot.showGrid(x=True,y=True); self.curve=self.plot.plot(pen=pg.mkPen('#4cc9f0',width=2)); gl.addWidget(self.plot)
        sensors=QWidget(); sl=QVBoxLayout(sensors); tabs.addTab(sensors,'All sensors'); self.table=QTableWidget(0,4); self.table.setHorizontalHeaderLabels(['Parameter','Value','Unit','UTC time']); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); sl.addWidget(self.table)
        diag=QWidget(); dl=QVBoxLayout(diag); tabs.addTab(diag,'Diagnostics'); self.codebtn=QPushButton('Read stored / pending / permanent codes'); self.codebtn.setEnabled(False); self.codebtn.clicked.connect(lambda:self.requests.put('codes')); dl.addWidget(self.codebtn); self.codes=QPlainTextEdit(); self.codes.setReadOnly(True); dl.addWidget(self.codes)
        rec=QWidget(); rl=QVBoxLayout(rec); tabs.addTab(rec,'Recording'); self.recbtn=QPushButton('Start CSV + SQLite recording'); self.recbtn.clicked.connect(self.toggle_record); self.recbtn.setEnabled(False); rl.addWidget(self.recbtn); self.recinfo=QLabel('No recording active'); rl.addWidget(self.recinfo); rl.addStretch()
        health=QWidget(); hl=QVBoxLayout(health); tabs.addTab(health,'Engine health'); self.health=QLabel('Waiting for readings'); self.health.setWordWrap(True); hl.addWidget(self.health); hl.addStretch()
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(200); self.log.setMaximumHeight(100); layout.addWidget(self.log)
        self.timer=QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(150)
    def connect_car(self):
        if self.worker and self.worker.is_alive(): return
        self.latest.clear(); self.history.clear(); self.rows.clear(); self.table.setRowCount(0); self.selector.clear(); self.origin=time.monotonic(); self.codes.clear(); self.health.setText('Waiting for readings')
        for n,c in self.cards.items(): c.setText(n.replace('_',' ')+'\n—')
        self.stop=threading.Event(); self.requests=queue.Queue(); self.demo=self.mode.currentIndex()==1; self.worker=Worker(self.port.text().strip(),self.out,self.stop,self.requests,self.demo); self.connect_btn.setEnabled(False); self.disconnect_btn.setEnabled(True); self.mode.setEnabled(False); self.status.setText('Connecting…'); self.worker.start()
    def disconnect_car(self):
        if self.worker: self.stop.set(); self.status.setText('Disconnecting…'); self.disconnect_btn.setEnabled(False)
    def toggle_record(self):
        if self.record: self.end_record(); return
        directory=QFileDialog.getExistingDirectory(self,'Choose recording folder',str(ROOT));
        if not directory: return
        tag=datetime.now().strftime('%Y%m%d_%H%M%S_%f'); self.session=tag; path=Path(directory)/f'corolla_{tag}.csv'
        try:
            self.record=path.open('w',newline='',encoding='utf-8'); self.writer=csv.writer(self.record); self.writer.writerow(['timestamp_utc','source','parameter','value','unit']); self.db=sqlite3.connect(Path(directory)/'corolla.sqlite3'); self.db.execute('CREATE TABLE IF NOT EXISTS readings(session TEXT, timestamp_utc TEXT, source TEXT, parameter TEXT, value TEXT, unit TEXT)'); self.db.commit(); self.recinfo.setText(str(path)); self.recbtn.setText('Stop recording')
        except Exception as e: self.log.appendPlainText(str(e)); self.end_record()
    def end_record(self):
        if self.record: self.record.close(); self.record=None
        if self.db: self.db.commit(); self.db.close(); self.db=None
        self.recbtn.setText('Start CSV + SQLite recording'); self.recinfo.setText('Recording stopped')
    def sample(self,ts,n,v,u):
        self.latest[n]=(v,u,time.monotonic()); display=f'{v:.2f}' if isinstance(v,(float,int)) else str(v)
        if n in self.cards: self.cards[n].setText(f'{n.replace("_"," ")}\n{display} {u}')
        if n not in self.rows: self.rows[n]=self.table.rowCount(); self.table.insertRow(self.rows[n])
        for col,value in enumerate([n,display,u,ts]): self.table.setItem(self.rows[n],col,QTableWidgetItem(value))
        if isinstance(v,(int,float)) and math.isfinite(v): self.history.setdefault(n,deque(maxlen=1200)).append((time.monotonic()-self.origin,v))
        if self.record:
            try:
                source='demo' if self.demo else 'vehicle'; self.writer.writerow([ts,source,n,v,u]); self.record.flush(); self.db.execute('INSERT INTO readings VALUES (?,?,?,?,?,?)',(self.session,ts,source,n,str(v),u))
            except Exception as e: self.log.appendPlainText(f'Recording error: {e}'); self.end_record()
    def tick(self):
        for _ in range(500):
            try: kind,*args=self.out.get_nowait()
            except queue.Empty: break
            if kind=='connected': self.status.setText(args[0]); self.selector.addItems(args[1]); self.codebtn.setEnabled(True); self.recbtn.setEnabled(True)
            elif kind=='sample': self.sample(*args)
            elif kind=='codes': self.codes.setPlainText(args[0])
            elif kind=='error': self.log.appendPlainText(args[0])
            elif kind=='missing':
                n=args[0]; self.latest.pop(n,None)
                if n in self.cards: self.cards[n].setText(n.replace('_',' ')+'\nNo response')
                if n in self.rows: self.table.setItem(self.rows[n],1,QTableWidgetItem('No response'))
            elif kind=='disconnected':
                self.status.setText('Disconnected — displayed history is not live'); self.connect_btn.setEnabled(True); self.disconnect_btn.setEnabled(False); self.mode.setEnabled(True); self.codebtn.setEnabled(False); self.recbtn.setEnabled(False); self.latest.clear(); self.end_record()
        if self.db: self.db.commit()
        n=self.selector.currentText(); points=self.history.get(n,[]); self.curve.setData([p[0] for p in points],[p[1] for p in points]); self.plot.setLabel('left',n)
        def get(n):
            x=self.latest.get(n); return x[0] if x and time.monotonic()-x[2]<15 and isinstance(x[0],(int,float)) else None
        a,b=get('SHORT_FUEL_TRIM_1'),get('LONG_FUEL_TRIM_1'); temp=get('COOLANT_TEMP'); volts=get('CONTROL_MODULE_VOLTAGE'); rpm=get('RPM'); lines=['Screening only — not a mechanical diagnosis. Thresholds are generic and depend on operating conditions.']
        if a is not None and b is not None: lines.append(f'Combined fuel trim: {a+b:.2f}% — '+('monitor if persistent' if abs(a+b)>10 else 'within generic ±10% screening range'))
        if temp is not None: lines.append(f'Coolant: {temp:.1f} °C'+(' — high temperature; check safely' if temp>=110 else ''))
        if volts is not None and rpm is not None and rpm>400: lines.append(f'Running voltage: {volts:.2f} V'+(' — outside generic screening range' if not 12.5<=volts<=15 else ''))
        self.health.setText('\n\n'.join(lines))
    def closeEvent(self,event):
        if self.worker and self.worker.is_alive(): self.stop.set(); self.worker.join(timeout=2)
        self.end_record(); event.accept()

if __name__=='__main__':
    app=QApplication(sys.argv); app.setStyle('Fusion'); w=Window(); w.show(); sys.exit(app.exec())
