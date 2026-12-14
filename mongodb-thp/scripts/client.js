// 부하 클라이언트 (mongosh). 환경변수로 동작을 정한다.
//   MODE   point | scan | churn
//   T0     시작 시각(ms epoch) — 여러 프로세스가 같은 순간에 시작/종료하도록 맞춘다
//   DUR    측정 시간(초)
//   N_DOCS 컬렉션 문서 수
//   RANGE  churn 한 번에 묶는 문서 수
const mode = process.env.MODE;
const t0 = Number(process.env.T0);
const end = t0 + Number(process.env.DUR) * 1000;
const N = Number(process.env.N_DOCS);
const RANGE = Number(process.env.RANGE || 200000);
const c = db.getSiblingDB('lab').t;

while (Date.now() < t0) sleep(5);

let ops = 0, docs = 0, errors = 0;
while (Date.now() < end) {
  try {
    if (mode === 'point') {
      // 임의 _id 100개를 한 번에 조회. 프로젝션에 g를 넣어 문서 본문(캐시)까지 읽게 한다
      const ids = [];
      for (let i = 0; i < 100; i++) ids.push(Math.floor(Math.random() * N));
      docs += c.find({ _id: { $in: ids } }, { _id: 0, g: 1 }).toArray().length;
    } else if (mode === 'scan') {
      // 일치하는 문서가 없는 조건으로 컬렉션 전체 스캔 (서버 쪽 메모리 접근만 남긴다)
      c.aggregate([{ $match: { g: -1 } }, { $count: 'n' }]).toArray();
      docs += N;
    } else if (mode === 'churn') {
      // 서버 힙을 크게 잡았다 놓는 집계: 그룹 5만 개 × 배열 누적. 디스크 spill은 금지
      const s = Math.floor(Math.random() * (N - RANGE));
      c.aggregate([
        { $match: { _id: { $gte: s, $lt: s + RANGE } } },
        { $group: { _id: { $mod: ['$_id', 50000] }, a: { $push: '$g' }, s: { $sum: '$g' } } },
        { $count: 'n' },
      ], { allowDiskUse: false }).toArray();
      docs += RANGE;
    }
    ops++;
  } catch (e) {
    errors++;
    if (errors === 1) print('ERR ' + e.message);
  }
}
print(JSON.stringify({ ops, docs, errors }));
