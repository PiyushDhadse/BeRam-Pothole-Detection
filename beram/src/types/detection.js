/**
 * @typedef {"minor" | "moderate" | "severe"} Severity
 *
 * @typedef {Object} Detection
 * @property {string} class
 * @property {number} confidence
 * @property {Severity} severity
 * @property {number} mask_area_pct
 * @property {[number, number, number, number]} bbox
 * @property {[number, number][]} polygon
 *
 * @typedef {Object} RoadReport
 * @property {string} id
 * @property {string} type
 * @property {Severity} severity
 * @property {number} confidence
 * @property {number} detections_count
 * @property {number} latitude
 * @property {number} longitude
 * @property {string} timestamp
 * @property {number} epoch
 * @property {string} image_url
 *
 * @typedef {Object} PredictResponse
 * @property {Detection[]} detections
 * @property {number} count
 * @property {boolean} report_created
 * @property {boolean} duplicate_skipped
 * @property {RoadReport | null} report
 * @property {string} annotated_image_base64
 *
 * @typedef {{ event: "new_report", report: RoadReport } | { event: "reset" }} WsMessage
 *
 * @typedef {"connecting" | "connected" | "disconnected"} WsStatus
 */

export {};
